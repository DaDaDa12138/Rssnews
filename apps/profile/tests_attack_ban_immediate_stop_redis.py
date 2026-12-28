"""NOT_RUN: real isolated Redis integration for immediate dry-run stop.

Prepared only and explicitly excluded from the targeted in-process CI. This case
must use a dedicated disposable isolated Redis, never production, shared or a
default Redis. It was not executed in this round; no Redis connection or key
mutation is attempted here.
"""

import unittest


@unittest.skip(
    "NOT_RUN: real isolated Redis integration prepared only and excluded from "
    "the targeted CI; requires separately authorized disposable isolated Redis"
)
class AttackBanImmediateStopRedisTests(unittest.TestCase):
    def test_short_ttl_records_unchanged_and_reenable(self):
        self.skipTest("NOT_RUN: real isolated Redis case not executed in this round")
