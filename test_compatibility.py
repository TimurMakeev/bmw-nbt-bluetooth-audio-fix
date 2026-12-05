"""Version-independent planning using synthetic executables."""
import unittest
from fixtures import audio_image, timer_image
from prepare import AUDIO_CONTEXT, Unsupported, audio_plan, timer_plan

class CompatibilityTests(unittest.TestCase):
    def test_audio_relocated_without_hash_allowlist(self):
        plans = [audio_plan(audio_image(va)) for va in (0xe939, 0xe9d9, 0x1e939)]
        self.assertEqual([p['va'] for p in plans], [0xe939, 0xe9d9, 0x1e939])
        self.assertEqual(len({p['replacement'] for p in plans}), 1)

    def test_unrelated_bytes_do_not_reject_same_code(self):
        for function, fixture in ((audio_plan, audio_image), (timer_plan, timer_image)):
            data = bytearray(fixture()); data[-1] = 123
            self.assertEqual(function(data)['va'], function(fixture())['va'])

    def test_changed_audio_code_refused(self):
        data = bytearray(audio_image()); data[0x310] ^= 1
        with self.assertRaises(Unsupported): audio_plan(data)

    def test_duplicate_audio_refused(self):
        with self.assertRaises(Unsupported): audio_plan(audio_image()+AUDIO_CONTEXT)

    def test_timer_relocation_and_named_target(self):
        for base in (0x08048000, 0x09048000):
            plan = timer_plan(timer_image(base))
            self.assertEqual(plan['va'], base+0x800)
            self.assertEqual(plan['replacement'], 'c3')
            self.assertEqual(plan['evidence']['request_play_va'], base+0x1200)

    def test_timer_must_target_requestplay(self):
        data = bytearray(timer_image()); data[0x1840] ^= 1
        with self.assertRaises(Unsupported): timer_plan(data)

    def test_pause_must_arm_ten_second_timer(self):
        data = bytearray(timer_image())
        off = data.index(bytes.fromhex('6810270000')); data[off+1] ^= 1
        with self.assertRaises(Unsupported): timer_plan(data)

    def test_wrong_cpu_refused(self):
        data = bytearray(audio_image()); data[18] = 40
        with self.assertRaises(Unsupported): audio_plan(data)

if __name__ == '__main__': unittest.main(verbosity=2)
