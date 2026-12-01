"""续答凭据：把一段长答复的后续分段绑定到同一问题与同一激活代际。

凭据是自描述的不透明令牌（``vc1.<base64url 载荷>.<载荷指纹>``）。
它不保存答复正文，只保存续接位置与代际坐标；第二段仍由同一份快照
确定性重算后切片，因此两段合起来不漏条、不重复同一条原文，也不可能
把新旧两个版本拼在一起。
"""

import base64
import binascii
import json
from dataclasses import asdict, replace

from ..model import Conflict, ContractError, encoded, fingerprint

KIND = 'lease-cont-v1'


def request_signature(request):
    """原问题签名。

    排除 ``cursor``（分段位置随段变化）与 ``request_id``（一次决定的
    幂等键，同一轮的不同分段必须使用不同请求体，因而应换用新的
    request_id），其余检索条件全部参与绑定，``at`` 也固定在首轮时刻。
    """
    return fingerprint(asdict(replace(request, cursor='', request_id='')))


def issue(request, snapshot, offset):
    """为从 ``offset`` 开始的下一段签发凭据。"""
    payload = {'kind': KIND, 'request': request_signature(request),
               'epoch': snapshot.epoch, 'version': snapshot.version,
               'digest': snapshot.digest, 'offset': offset}
    body = base64.urlsafe_b64encode(encoded(payload).encode('utf-8')).decode('ascii')
    return f'{KIND}.{body}.{fingerprint(payload)[:32]}'


def open_seal(cursor):
    """解析并校验凭据完整性；结构或指纹损坏一律 422。"""
    parts = cursor.split('.')
    if len(parts) != 3 or parts[0] != KIND:
        raise ContractError('INVALID_CONTINUATION')
    try:
        raw = base64.urlsafe_b64decode(parts[1].encode('ascii'))
        payload = json.loads(raw.decode('utf-8'))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise ContractError('INVALID_CONTINUATION') from None
    if not isinstance(payload, dict) or payload.get('kind') != KIND:
        raise ContractError('INVALID_CONTINUATION')
    if fingerprint(payload)[:32] != parts[2]:
        raise ContractError('INVALID_CONTINUATION')
    offset, epoch, version = payload.get('offset'), payload.get('epoch'), payload.get('version')
    if (type(offset) is not int or offset < 1 or type(epoch) is not int or epoch < 0
            or type(version) is not int or version < 0
            or not isinstance(payload.get('request'), str)
            or not isinstance(payload.get('digest'), str)):
        raise ContractError('INVALID_CONTINUATION')
    return payload


def offset_for(request, snapshot, policy):
    """校验续答请求并返回本段在整轮序列中的起始偏移。

    无 cursor 时是首轮，偏移为 0。带 cursor 时依次检查分页开关、
    凭据完整性、问题一致性与代际坐标；代际已移动（条款库发布、停办
    或回滚）时整轮作废，调用方应提示重新提问。
    """
    if not request.cursor:
        return 0
    if not policy.pageable:
        raise ContractError('PAGING_UNSUPPORTED')
    seal = open_seal(request.cursor)
    if seal['request'] != request_signature(request):
        raise ContractError('CONTINUATION_REQUEST_MISMATCH')
    coordinates = (snapshot.epoch, snapshot.version, snapshot.digest)
    if (seal['epoch'], seal['version'], seal['digest']) != coordinates:
        raise Conflict('CONTINUATION_VOIDED_REASK')
    return seal['offset']
