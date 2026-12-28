# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
# Licensed under the Apache License, Version 2.0.

import unittest
from unittest.mock import Mock

from yr.datasystem.kv_client import KVClient, WriteMode


class ImmutableWritesTest(unittest.TestCase):
    def setUp(self):
        self.client = KVClient.__new__(KVClient)
        self.client._endpoint = ("worker", 1337)
        self.client._client = Mock(
            spec=["SetImmutable", "SetImmutableBatch", "SetImmutableBatchConfirmed"]
        )
        self.ok = Mock()
        self.ok.is_error.return_value = False

    def test_confirmed_nx_outcomes_and_buffer_snapshots(self):
        publish = self.client._client.SetImmutableBatchConfirmed
        publish.return_value = [(self.ok, True, False), (self.ok, False, False)]
        source = bytearray(b"payload!")
        entries = [("a", memoryview(source)[1:-1].toreadonly()), ("b", b"bytes")]

        result = self.client.set_immutable_batch_confirmed(entries)

        self.assertEqual(result, [(True, False), (False, False)])
        keys, buffers, mode, host, port = publish.call_args[0]
        self.assertEqual(keys, ["a", "b"])
        self.assertEqual(bytes(buffers[0]), b"ayload")
        self.assertEqual(bytes(buffers[1]), b"bytes")
        self.assertEqual((mode, host, port), (WriteMode.NONE_L2_CACHE.value, "worker", 1337))
        self.client.set_immutable_batch_confirmed(entries, frozen=True)
        borrowed = publish.call_args[0][1][0]
        self.assertTrue(borrowed.readonly)
        self.assertIs(borrowed.obj, source)
        self.assertEqual(bytes(borrowed), b"ayload")
        source[1] = 0
        self.assertEqual(bytes(buffers[0]), b"ayload")
        self.client._client.SetImmutableBatch.assert_not_called()

    def test_confirmed_rejects_bad_inputs_or_missing_binding_before_publish(self):
        publish = self.client._client.SetImmutableBatchConfirmed
        for flags in (dict(frozen=1), dict(durable=None), dict(frozen=True, durable=True)):
            with self.subTest(flags=flags), self.assertRaises((ValueError, TypeError)):
                self.client.set_immutable_batch_confirmed([("a", bytearray(b"live"))], **flags)
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.client.set_immutable_batch_confirmed([("a", bytearray(b"live"))], frozen=True)
        for entries in ([], [("a", b"")], [("a", b"x")] * 2, [(str(i), b"x") for i in range(257)]):
            with self.assertRaises(ValueError):
                self.client.set_immutable_batch_confirmed(entries)
        publish.assert_not_called()

        self.client._endpoint = None
        self.assertFalse(self.client.supports_immutable_confirmed)
        self.client._endpoint = ("worker", 1337)
        self.client._client = Mock(spec=["SetImmutableBatch"])
        self.assertFalse(self.client.supports_immutable_confirmed)
        with self.assertRaises(NotImplementedError):
            self.client.set_immutable_batch_confirmed([("a", b"x")])
        self.client._client.SetImmutableBatch.assert_not_called()

    def test_malformed_or_partial_confirmation_is_not_success(self):
        publish = self.client._client.SetImmutableBatchConfirmed
        error = Mock()
        error.is_error.return_value = True
        error.to_string.return_value = "lost response"
        fresh = (self.ok, True, False)
        for replies, pattern in (
            ([fresh], "incomplete"),
            ([fresh, (self.ok, True)], "invalid"),
            ([fresh, (self.ok, True, True)], "invalid"),
            ([fresh, (error, True, False)], "index 1: lost response"),
        ):
            publish.return_value = replies
            with self.assertRaisesRegex(RuntimeError, pattern):
                self.client.set_immutable_batch_confirmed([("a", b"x"), ("b", b"y")])

    def test_batch_statuses_and_validation(self):
        publish = self.client._client.SetImmutableBatch
        error = Mock()
        error.is_error.return_value = True
        error.to_string.return_value = "busy"
        publish.return_value = [self.ok, self.ok]
        self.client.set_immutable_batch([("a", b"1"), ("b", b"2")], durable=True)
        keys, buffers, mode, host, port = publish.call_args[0]
        self.assertEqual(keys, ["a", "b"])
        self.assertEqual([bytes(view) for view in buffers], [b"1", b"2"])
        self.assertEqual((mode, host, port), (WriteMode.WRITE_THROUGH_L2_CACHE.value, "worker", 1337))

        publish.return_value = [self.ok, error]
        with self.assertRaisesRegex(RuntimeError, r"indices \[1\].*busy"):
            self.client.set_immutable_batch([("a", b"1"), ("b", b"2")])
        publish.return_value = [self.ok]
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            self.client.set_immutable_batch([("a", b"1"), ("b", b"2")])

        for invalid in ([], [("k", b"a"), ("k", b"b")], [("k", b"")], [("k", b"x")] * 257):
            with self.assertRaises(ValueError):
                self.client.set_immutable_batch(invalid)
        with self.assertRaises(TypeError):
            self.client.set_immutable_batch([("a", b"1")], durable=1)

    def test_single_immutable_write(self):
        publish = self.client._client.SetImmutable
        publish.return_value = self.ok
        self.client.set_immutable("k", b"value", durable=True, dependencies=["dep", "dep"])
        key, view, mode, host, port, deps = publish.call_args[0]
        self.assertEqual((key, bytes(view), mode, host, port, deps),
                         ("k", b"value", WriteMode.WRITE_THROUGH_L2_CACHE.value, "worker", 1337, {"dep"}))

        with self.assertRaises(TypeError):
            self.client.set_immutable("k", b"value", dependencies="dep")
        publish.return_value.is_error.return_value = True
        publish.return_value.to_string.return_value = "rejected"
        with self.assertRaisesRegex(RuntimeError, "rejected"):
            self.client.set_immutable("k", b"value")

        self.client._endpoint = None
        with self.assertRaises(ValueError):
            self.client.set_immutable("k", b"value")


if __name__ == "__main__":
    unittest.main()
