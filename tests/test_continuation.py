import base64
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request as Call, urlopen

from cellarnote.http_api import Server
from cellarnote.model import Conflict, ContractError, fingerprint
from tests.fixture import Base, QUERY, REGISTRY


def clause(key, body, **extra):
    row = {'key': key, 'revision': 1, 'title': f'换锁登记流程{key}款', 'body': body,
           'region': 'central', 'starts': 11000, 'ends': 20000}
    row.update(extra)
    return row


def publish_body(records, selection=None, expected_epoch=0, policy=None):
    body = {'expected_epoch': expected_epoch, 'records': list(records)}
    body['policy'] = policy if policy is not None else {'selection': selection or {}}
    return body


LONG_BODIES = ('换锁登记流程甲款。', '换锁登记流程乙款。', '换锁登记流程丙款。')


class ContinuationRoundTrip(Base):
    def setUp(self):
        super().setUp()
        self.desk.catalog.promote(publish_body(
            [clause(f'c{i}', body) for i, body in enumerate(LONG_BODIES)],
            selection={'character_budget': 200}))
        self.query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}

    def pull_all(self, first_request=None):
        pages = [self.desk.find(first_request or self.query)]
        cursor = pages[0].get('continuation')
        index = 1
        while cursor:
            pages.append(self.desk.find(
                {**self.query, 'request_id': f'segment-{index}', 'cursor': cursor}))
            cursor = pages[-1].get('continuation')
            index += 1
        return pages

    def test_segments_together_cover_every_item_once(self):
        pages = self.pull_all()
        self.assertEqual([[item['key'] for item in page['items']] for page in pages],
                         [['c0'], ['c1'], ['c2']])
        self.assertIsNotNone(pages[0]['continuation'])
        self.assertIsNone(pages[-1]['continuation'])
        quotes = [quote for page in pages for quote in page['citations']]
        # 不漏条：每条规范序中的条款恰好出现在一段；不重复同一条原文
        self.assertEqual([quote['document'] for quote in quotes], ['c0', 'c1', 'c2'])
        self.assertEqual(len({quote['digest'] for quote in quotes}), len(quotes))
        # 两段（及全部段）来自同一个版本，不拼接新旧版
        self.assertEqual({quote['version'] for quote in quotes}, {1})
        self.assertLessEqual(sum(len(quote['quote']) for quote in quotes), 200)
        # 字数预算按整轮累计：每段引文 9 字，剩余预算逐段递减
        self.assertEqual([page['unused_characters'] for page in pages], [191, 182, 173])

    def test_continuation_retry_is_idempotent(self):
        first = self.desk.find(self.query)
        follow = {**self.query, 'request_id': 'follow-up', 'cursor': first['continuation']}
        second = self.desk.find(follow)
        self.assertEqual(self.desk.find(follow), second)

    def test_request_id_can_change_between_segments(self):
        first = self.desk.find({**self.query, 'request_id': 'round-one'})
        second = self.desk.find({**self.query, 'request_id': 'round-two',
                                 'cursor': first['continuation']})
        self.assertEqual([item['key'] for item in second['items']], ['c1'])
        self.assertTrue(second['continuation'])

    def test_cursor_cannot_be_reused_with_another_question(self):
        first = self.desk.find(self.query)
        with self.assertRaisesRegex(ContractError, 'CONTINUATION_REQUEST_MISMATCH'):
            self.desk.find({'query': '潮损理赔受理', 'at': 12000, 'limit': 1,
                            'cursor': first['continuation']})

    def test_malformed_cursor_rejected(self):
        with self.assertRaisesRegex(ContractError, 'INVALID_CONTINUATION'):
            self.desk.find({**self.query, 'cursor': 'not-a-seal'})

    def test_tampered_cursor_rejected(self):
        first = self.desk.find(self.query)
        kind, body, _signature = first['continuation'].split('.')
        payload = json.loads(base64.urlsafe_b64decode(body))
        payload['offset'] = 99
        forged = '.'.join([
            kind,
            base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode(),
            fingerprint(payload)[:32],
        ])
        with self.assertRaisesRegex(ContractError, 'INVALID_CONTINUATION'):
            self.desk.find({**self.query, 'cursor': forged})


class ContinuationGenerationChange(Base):
    def setUp(self):
        super().setUp()
        self.desk.catalog.promote(publish_body(
            [clause(f'c{i}', body) for i, body in enumerate(LONG_BODIES)],
            selection={'character_budget': 200}))
        self.query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}
        self.cursor = self.desk.find(self.query)['continuation']

    def follow(self, request_id='after-change'):
        return self.desk.find({**self.query, 'request_id': request_id, 'cursor': self.cursor})

    def test_publish_voids_the_whole_round(self):
        self.desk.catalog.promote(publish_body(
            [clause('c9', '换锁登记流程新款条文。')], expected_epoch=1))
        with self.assertRaisesRegex(Conflict, 'CONTINUATION_VOIDED_REASK'):
            self.follow()

    def test_hold_voids_the_whole_round(self):
        self.desk.catalog.hold({'expected_epoch': 1, 'key': 'c0', 'revision': 1,
                                 'blocked': True, 'reason': '交接冻结'})
        with self.assertRaisesRegex(Conflict, 'CONTINUATION_VOIDED_REASK'):
            self.follow()

    def test_rollback_voids_the_whole_round(self):
        self.desk.catalog.promote(publish_body(
            [clause('c2', '换锁登记流程新版丙款。', revision=2)], expected_epoch=1))
        self.desk.catalog.restore({'expected_epoch': 2, 'version': 1})
        with self.assertRaisesRegex(Conflict, 'CONTINUATION_VOIDED_REASK'):
            self.follow()

    def test_fresh_question_restarts_after_void(self):
        self.desk.catalog.promote(publish_body(
            [clause('c9', '换锁登记流程新款条文。')], expected_epoch=1))
        with self.assertRaises(Conflict):
            self.follow()
        fresh = self.desk.find({**self.query, 'request_id': 're-ask'})
        self.assertEqual(fresh['version'], 2)
        self.assertEqual([item['key'] for item in fresh['items']], ['c0'])
        self.assertTrue(fresh['items'])


class CumulativeBudget(Base):
    def test_character_budget_accumulates_across_segments(self):
        self.desk.catalog.promote(publish_body(
            [clause('c0', '换锁登记流程甲款。'), clause('c1', '换锁登记流程乙款。')],
            selection={'character_budget': 25}))
        query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}
        first = self.desk.find(query)
        second = self.desk.find({**query, 'request_id': 'p2', 'cursor': first['continuation']})
        # 每段引文 9 字：首轮后剩 16，次轮再扣 9 剩 7 —— 预算不按段重置
        self.assertEqual(first['unused_characters'], 16)
        self.assertEqual(second['unused_characters'], 7)
        self.assertEqual([q['quote'] for q in first['citations'] + second['citations']],
                         ['换锁登记流程甲款。', '换锁登记流程乙款。'])

    def test_budget_exhaustion_truncates_the_round(self):
        self.desk.catalog.promote(publish_body(
            [clause(f'c{i}', body) for i, body in enumerate(LONG_BODIES)],
            selection={'character_budget': 20}))
        query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}
        first = self.desk.find(query)
        second = self.desk.find({**query, 'request_id': 'p2', 'cursor': first['continuation']})
        # 前两条各 9 字共 18，第三条只剩 2 字预算被截断，不再进入任何段
        self.assertEqual([item['key'] for item in first['items'] + second['items']], ['c0', 'c1'])
        self.assertIsNone(second['continuation'])
        self.assertEqual(second['omitted_support'].get('REMAINING_BUDGET_LIMIT'), 1)
        self.assertLessEqual(
            sum(len(q['quote']) for page in (first, second) for q in page['citations']), 20)


class PagingSwitch(Base):
    def setUp(self):
        super().setUp()
        self.desk.catalog.promote(publish_body(
            [clause('c0', '换锁登记流程甲款。'), clause('c1', '换锁登记流程乙款。')],
            selection={'pageable': False, 'character_budget': 200}))
        self.query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}

    def test_disabled_policy_emits_no_credential(self):
        page = self.desk.find(self.query)
        self.assertEqual([item['key'] for item in page['items']], ['c0'])
        self.assertIsNone(page['continuation'])

    def test_cursor_rejected_under_disabled_policy(self):
        with self.assertRaisesRegex(ContractError, 'PAGING_UNSUPPORTED'):
            self.desk.find({**self.query, 'cursor': 'lease-cont-v1.x.y'})


class SampleRegistryContinuation(Base):
    def test_sample_query_pages_visible_clauses_without_private(self):
        self.publish()
        query = {**QUERY, 'limit': 1, 'request_id': 'sample-round'}
        first = self.desk.find(query)
        self.assertEqual([item['key'] for item in first['items']], ['first'])
        self.assertTrue(first['continuation'])
        second = self.desk.find({**query, 'request_id': 'sample-segment-2',
                                 'cursor': first['continuation']})
        self.assertEqual([item['key'] for item in second['items']], ['backup'])
        self.assertIsNone(second['continuation'])
        documents = [q['document'] for page in (first, second) for q in page['citations']]
        self.assertNotIn('private', documents)
        digests = [q['digest'] for page in (first, second) for q in page['citations']]
        self.assertEqual(len(digests), len(set(digests)))


class HttpContinuation(Base):
    def test_http_continuation_and_void_status(self):
        with Server(('127.0.0.1', 0), self.home) as server:
            runner = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02})
            runner.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'

                def post(path, payload):
                    req = Call(base + path, data=json.dumps(payload).encode(),
                                headers={'Content-Type': 'application/json'})
                    try:
                        with urlopen(req, timeout=3) as response:
                            return response.status, json.load(response)
                    except HTTPError as error:
                        return error.code, json.load(error)

                code, _ = post('/releases', publish_body(
                    [clause(f'c{i}', body) for i, body in enumerate(LONG_BODIES)],
                    selection={'character_budget': 200}))
                self.assertEqual(code, 200)
                query = {'query': '换锁登记流程', 'at': 12000, 'limit': 1}
                code, first = post('/answer-lease', query)
                self.assertEqual(code, 200)
                self.assertEqual([i['key'] for i in first['items']], ['c0'])
                code, second = post('/answer-lease', {**query, 'request_id': 'http-seg2',
                                                      'cursor': first['continuation']})
                self.assertEqual(code, 200)
                self.assertEqual([i['key'] for i in second['items']], ['c1'])
                code, bad = post('/answer-lease', {**query, 'cursor': 'garbage'})
                self.assertEqual(code, 422)
                self.assertEqual(bad['error'], 'INVALID_CONTINUATION')
                post('/releases', publish_body([clause('c9', '换锁登记流程新款条文。')],
                                               expected_epoch=1))
                code, voided = post('/answer-lease', {**query, 'request_id': 'http-seg2-retry',
                                                      'cursor': first['continuation']})
                self.assertEqual(code, 409)
                self.assertEqual(voided['error'], 'CONTINUATION_VOIDED_REASK')
            finally:
                server.shutdown()
                runner.join(timeout=3)
