# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
# Licensed under the Apache License, Version 2.0.

import unittest
from unittest.mock import Mock

from yr.datasystem.kv_client import KVClient


def memory_key(prefix, length, middle="data2"):
    return f"hs1.{prefix * 64}.m.{middle}.{'b' * 64}.{length}.{'c' * 64}"


class IntervalReadsTest(unittest.TestCase):
    def setUp(self):
        self.client = KVClient.__new__(KVClient)
        self.client._interval_reads_enabled = True
        self.client._client = Mock(spec=["ReadIntervals", "ReadPackedIntervals"])
        self.read = self.client._client.ReadIntervals
        self.packed = self.client._client.ReadPackedIntervals
        self.ok = Mock()
        self.ok.is_error.return_value = False

    @staticmethod
    def buffer(size):
        buffer = Mock()
        buffer.GetSize.return_value = size
        return buffer

    def test_order_and_repeated_keys_use_rounds(self):
        first = [self.buffer(2), self.buffer(4)]
        second = [self.buffer(1)]
        self.read.side_effect = [(self.ok, first), (self.ok, second)]
        intervals = [("k1", 0, 2), ("k2", 3, 4), ("k1", 5, 1)]

        result = self.client.read_intervals(intervals)

        self.assertEqual(result.native_calls, 2)
        self.assertIs(result[0]._state_val_buffer, first[0])
        self.assertIs(result[1]._state_val_buffer, first[1])
        self.assertIs(result[2]._state_val_buffer, second[0])
        self.assertEqual(self.read.call_args_list[0].args[0], [("k1", 0, 2), ("k2", 3, 4)])
        self.assertEqual(self.read.call_args_list[1].args[0], [("k1", 5, 1)])

    def test_invalid_inputs_fail_before_native_read(self):
        for intervals in (
            [("", 0, 1)],
            [("k", -1, 1)],
            [("k", 0, 0)],
            [("k", 0, True)],
            [("k", 1 << 64, 1)],
            [("k", 0, 1 << 64)],
        ):
            with self.subTest(intervals=intervals), self.assertRaises(ValueError):
                self.client.read_intervals(intervals)
        self.read.assert_not_called()
        empty = self.client.read_intervals([])
        self.assertEqual(empty, [])
        self.assertEqual(empty.native_calls, 0)
        self.read.assert_not_called()

    def test_missing_binding_or_error_is_not_success(self):
        self.assertTrue(self.client.supports_read_intervals())
        self.client._client = Mock(spec=["GetReadOnlyBuffers"])
        self.assertFalse(self.client.supports_read_intervals())
        with self.assertRaises(RuntimeError):
            self.client.read_intervals([("k", 0, 1)])
        self.read.assert_not_called()

        self.client._client = Mock(spec=["ReadIntervals"])
        self.client._interval_reads_enabled = False
        self.assertFalse(self.client.supports_read_intervals())

        self.client._interval_reads_enabled = True
        error = Mock()
        error.is_error.return_value = True
        error.to_string.return_value = "range unavailable"
        self.client._client.ReadIntervals.return_value = (error, [])
        with self.assertRaisesRegex(RuntimeError, "range unavailable"):
            self.client.read_intervals([("k", 0, 1)])

        self.client._client.ReadIntervals.return_value = (self.ok, [None])
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            self.client.read_intervals([("k", 0, 1)])
        bad = self.buffer(2)
        self.client._client.ReadIntervals.return_value = (self.ok, [bad])
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            self.client.read_intervals([("k", 0, 1)])
        self.client._client.ReadIntervals.return_value = (self.ok, [])
        with self.assertRaisesRegex(RuntimeError, "result count"):
            self.client.read_intervals([("k", 0, 1)])

    def test_packed_read_slices_sorted_group(self):
        self.assertTrue(self.client.supports_packed_intervals())
        self.client.set_packed_intervals(True)
        key = memory_key("a", 16)
        output = self.buffer(6)
        self.packed.return_value = (self.ok, [output])

        result = self.client.read_intervals([(key, 6, 2), (key, 0, 4)])

        self.assertEqual(result.native_calls, 1)
        self.assertEqual(len(result), 2)
        self.assertEqual([(item.start, item.end) for item in result], [(4, 6), (0, 4)])
        self.read.assert_not_called()
        call = self.packed.call_args.args[0]
        self.assertEqual(call, [(key, 0, 4), (key, 6, 2)])

    def test_packed_singletons_use_regular_round(self):
        self.client.set_packed_intervals(True)
        key = memory_key("d", 8)
        output = self.buffer(3)
        self.read.return_value = (self.ok, [output])

        result = self.client.read_intervals([(key, 1, 3)])

        self.assertEqual(result.native_calls, 1)
        self.assertEqual(self.read.call_args.args[0], [(key, 1, 3)])
        self.packed.assert_not_called()

    def test_packed_rejects_bad_key_overlap_and_missing_binding(self):
        key = memory_key("e", 16)
        self.client.set_packed_intervals(True)
        for intervals in (
            [("plain", 0, 1), ("plain", 1, 1)],
            [(key, 2, 4), (key, 4, 2)],
            [(key, 0, 17), (key, 17, 1)],
        ):
            with self.subTest(intervals=intervals), self.assertRaises(ValueError):
                self.client.read_intervals(intervals)
        self.packed.assert_not_called()

        self.client._client = Mock(spec=["ReadIntervals"])
        self.assertFalse(self.client.supports_packed_intervals())
        with self.assertRaises(RuntimeError):
            self.client.set_packed_intervals(True)
        self.assertTrue(self.client.packed_intervals)


if __name__ == "__main__":
    unittest.main()
