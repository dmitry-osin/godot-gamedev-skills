"""Offline checks for Android run isolation and restoration."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from quality_presets import detached, isolated_editor, preview

BINDING = b'[runnable_presets]\nAndroid="Phone"\n'
ANDROID = b'[preset.0]\nname="Phone"\nplatform="Android"\n'
ACTIVE = BINDING + ANDROID


class Presets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root/'export_presets.cfg'
        self.info = {}

    def scope(self):
        return isolated_editor(self.root, self.root, self.info)

    def test_new_and_legacy_preserve_other_platforms(self):
        body = (BINDING + b'"Windows Desktop"="PC"\n' + ANDROID +
                b'runnable = true ; old flag\n[preset.0.options]\nrunnable=true\n'
                b'[preset.1]\nname="PC"\nplatform="Windows Desktop"\nrunnable=true\n'
                b'[preset.2]\nname="Tablet"\nplatform="Android"\nrunnable=true')
        expected = body.replace(b'Android="Phone"', b'').replace(b'true ;', b'false ;')
        expected = expected[:-4] + b'false'
        self.assertEqual(detached(body), expected)
        self.assertEqual(detached(expected), expected)

    def test_escape_bom_crlf_comments(self):
        key = '"Android" = "Режим ; \\"A\\""'
        text = ('\ufeff[runnable_presets] ; comment\r\n  ' + key +
                '  ; kept\r\n[preset.0]\r\nplatform="Android"\r\n'
                'name="Режим ; \\"A\\""\r\n[preset.0.options]\r\n'
                'script="line 1\n[runnable_presets]\nAndroid=\\"fake\\"\nend"')
        self.assertEqual(detached(text.encode()),text.replace(key,'').encode())

    def test_legacy_only_and_inactive(self):
        self.assertEqual(detached(ANDROID+b'runnable=true'), ANDROID+b'runnable=false')
        for data in (b'', ANDROID, ANDROID+b'runnable=false', BINDING,
                     BINDING+ANDROID.replace(b'Phone',b'Other')):
            with self.subTest(data=data):
                self.assertEqual(detached(data), data)

    def test_multiline_variants(self):
        extra = (b'export_filter="customized"\r\ncustomized_files={\r\n'
                 b'"res://Main.tscn": 1\r\n}\r\n'
                 b'other=Array[Dictionary]([\n{"x": [1, # ]\n"=;[preset.1]}"]}\n])\n')
        for data in (ANDROID, ACTIVE, ACTIVE+b'runnable=true\n'):
            with self.subTest(data=data):
                self.assertEqual(detached(data+extra), detached(data)+extra)
        self.assertEqual(detached(ACTIVE+extra+b'runnable=true'),
                         detached(ACTIVE)+extra+b'runnable=false')

    def test_malformed_variants(self):
        for suffix in (b'x={\n', b'x=[1}', b'x=Array(1', b'x=1]', b'x={\n"bad": "x\n}'):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                detached(ACTIVE+suffix)

    def test_ambiguous(self):
        for data in (ACTIVE+ANDROID, BINDING+BINDING, ACTIVE+b'runnable=1',
                     ACTIVE+b'platform="Android"', ACTIVE+b'name="X"', b'\xff',
                     ACTIVE+ANDROID.replace(b'preset.0',b'preset.1'), BINDING+b'[preset.0]\nname="'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                detached(data)

    def test_no_write_without_active_binding(self):
        for data in (None, ANDROID):
            if data:
                self.path.write_bytes(data)
            with patch.object(Path,'write_bytes',side_effect=AssertionError):
                with self.scope():
                    self.assertEqual(self.info['action'],'unchanged')
                self.assertEqual(preview(self.root)['action'],'unchanged')

    def test_preview_and_round_trip(self):
        self.path.write_bytes(ACTIVE)
        self.assertEqual(preview(self.root)['action'],'planned')
        self.assertEqual(self.path.read_bytes(),ACTIVE)
        with self.scope():
            self.assertEqual(self.path.read_bytes(),detached(ACTIVE))
        self.assertTrue(self.info['restored'])
        self.assertEqual(self.path.read_bytes(),ACTIVE)

    def test_exceptions_restore(self):
        for failure in (TimeoutError, RuntimeError):
            self.path.write_bytes(ACTIVE)
            with self.assertRaises(failure), self.scope():
                raise failure()
            self.assertTrue(self.info['restored'])
            self.assertEqual(self.path.read_bytes(),ACTIVE)

    def test_unexpected_editor_write(self):
        self.path.write_bytes(ACTIVE)
        with self.assertRaisesRegex(ValueError,'changed'), self.scope():
            self.path.write_bytes(b'changed')
        self.assertEqual(self.path.read_bytes(),ACTIVE)
        self.assertTrue(self.info['restored'])

    def test_unchanged_is_checked(self):
        for before, after in ((None, ANDROID), (ANDROID, None), (ANDROID, b'; changed')):
            self.path.unlink(missing_ok=True)
            if before is not None:
                self.path.write_bytes(before)
            with self.subTest(before=before, after=after), self.assertRaisesRegex(ValueError,'changed'), self.scope():
                if after is None:
                    self.path.unlink()
                else:
                    self.path.write_bytes(after)

    def test_partial_apply_preserves_cause(self):
        write = self.path.write_bytes
        for broken in (False, True):
            write(ACTIVE)
            def partial(data):
                if data != ACTIVE:
                    write(data[:9])
                    raise OSError('partial apply')
                if broken:
                    raise OSError('rollback failed')
                return write(data)
            with self.subTest(broken=broken), patch.object(Path,'write_bytes',side_effect=partial):
                with self.assertRaisesRegex((OSError,ValueError),'partial apply') as failure, self.scope():
                    self.fail('editor ran')
                self.assertEqual('rollback failed' in str(failure.exception), broken)
                self.assertEqual(self.info['restored'], not broken)
                self.assertEqual(self.path.read_bytes()==ACTIVE, not broken)

    def test_restoration_is_verified(self):
        self.path.write_bytes(ACTIVE)
        write = self.path.write_bytes
        def drop_restore(data):
            if data != ACTIVE:
                return write(data)
        with patch.object(Path,'write_bytes',side_effect=drop_restore):
            with self.assertRaisesRegex(ValueError,'restoration'), self.scope():
                pass
        self.assertFalse(self.info['restored'])

    def test_hardlink_refused(self):
        other = self.root/'original'
        other.write_bytes(ACTIVE)
        try:
            self.path.hardlink_to(other)
        except OSError:
            # Exercise the same metadata check on filesystems without link support.
            from types import SimpleNamespace
            from quality_presets import read_preset
            with patch.object(Path,'stat',return_value=SimpleNamespace(
                    st_mode=other.stat().st_mode, st_nlink=2)), self.assertRaises(ValueError):
                read_preset(other)
            return
        with self.assertRaises(ValueError), self.scope():
            self.fail('unexpected editor call')
        self.assertEqual(other.read_bytes(),ACTIVE)

    def test_outside_workspace(self):
        self.path.write_bytes(ACTIVE)
        with self.assertRaises(ValueError), isolated_editor(self.root,self.root/'other',{}):
            self.fail('unexpected editor call')
        self.assertEqual(self.path.read_bytes(),ACTIVE)


if __name__ == '__main__':
    unittest.main()
