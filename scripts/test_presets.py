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

    def test_quoted_keys_and_string_names(self):
        for name in (b'"Phone\t1"', b'"Phone\n2"', b'&"Mobile"', b'"A=B"', b'"a\\"b"'):
            with self.subTest(name=name):
                key = b'"Android" = '+name
                extra = b'"custom=flag"=123\n"key\\\"=value"=";#"\n'
                body = (b'[runnable_presets]\n'+key+b' ; keep\n'+extra+
                        ANDROID.replace(b'"Phone"',name)+extra)
                self.assertEqual(detached(body),body.replace(key,b''))
                self.assertEqual(detached(body.replace(key,b'')),body.replace(key,b''))
                self.path.write_bytes(body)
                with self.scope():
                    self.assertEqual(self.path.read_bytes(),body.replace(key,b''))
                self.assertEqual(self.path.read_bytes(),body)

    def test_mixed_variant_strings(self):
        body = BINDING + ANDROID.replace(b'"Phone"',b'&"Phone"')
        self.assertEqual(detached(body),body.replace(b'Android="Phone"',b''))
        for data in (ACTIVE+b'"custom=x"bad=1', ACTIVE+b'"name"="Other"',
                     ACTIVE+b'"broken=x=1', ACTIVE+b'"custom" no assignment',
                     ACTIVE.replace(b'"Phone"',b'&false')):
            with self.subTest(data=data), self.assertRaises(ValueError):
                detached(data)

    def test_multiline_variants(self):
        extra = (b'export_filter="customized"\r\ncustomized_files={\r\n'
                 b'"res://Main.tscn": 1\r\n}\r\n'
                 b'other=Array[Dictionary]([\n{"x": [1, # ]\n"=;[preset.1]}"]}\n])\n')
        for data in (ANDROID, ACTIVE, ACTIVE+b'runnable=true\n'):
            with self.subTest(data=data):
                self.assertEqual(detached(data+extra), detached(data)+extra)
        self.assertEqual(detached(ACTIVE+extra+b'runnable=true'),
                         detached(ACTIVE)+extra+b'runnable=false')

    def test_unquoted_key_characters(self):
        for key in (b'tag#1',b'note(foo',b'tag)',b'note{',b'note}',b'arch-x',b'tag:a'):
            with self.subTest(key=key):
                extra = key+b'=42 ; keep # and (\r\n'
                data = ACTIVE+extra+b'runnable=true # comment'
                expected = data.replace(b'Android="Phone"',b'').replace(b'true',b'false')
                self.assertEqual(detached(data),expected)
                self.assertEqual(detached(ANDROID+extra),ANDROID+extra)
                self.path.write_bytes(data)
                with self.scope():
                    self.assertEqual(self.path.read_bytes(),expected)
                self.assertEqual(self.path.read_bytes(),data)

    def test_binding_key_spacing(self):
        for key in (b'Android',b'And roid',b'And\troid',b'And\vroid',b'And\r\nroid',
                    b'"And\\u0072oid"',b'"And\\U000072oid"'):
            with self.subTest(key=key):
                entry = key+b' = "Phone"'
                src = b'\xef\xbb\xbf[runnable_presets]\r\n  '+entry+b' ; keep\r\n'+ANDROID
                self.path.write_bytes(src)
                self.assertEqual(preview(self.root)['action'],'planned')
                self.assertEqual(self.path.read_bytes(),src)
                with self.scope():
                    self.assertEqual(self.path.read_bytes(),src.replace(entry,b''))
                self.assertEqual(self.path.read_bytes(),src)
                self.assertTrue(self.info['restored'])

    def test_distinct_and_duplicate_keys(self):
        for key in ('"And roid"','"And\troid"','And\u00a0roid','And\u2028roid','Android\u00a0'):
            data = ACTIVE.replace(b'Android=',key.encode()+b'=')
            with self.subTest(key=key):
                self.assertEqual(detached(data),data)
        for data in (ACTIVE.replace(b'Android=',b'And roid="Other"\nAndroid='),
                     ANDROID+b'run nable=true\nrunnable=false',
                     ANDROID+b'plat\tform="Windows Desktop"',ANDROID+b'n ame="Other"'):
            self.path.write_bytes(data)
            with self.subTest(data=data), self.assertRaises(ValueError), self.scope():
                self.fail('ambiguous key reached editor')
            self.assertEqual(self.path.read_bytes(),data)

    def test_escaped_literal_key(self):
        literal = ACTIVE.replace(b'Android=',br'"And\\U000072oid"=')
        self.assertEqual(detached(literal),literal)
        with self.assertRaises(ValueError):
            detached(ACTIVE.replace(b'Android=',br'"And\UFFFFFFoid"='))

    def test_legacy_key_spacing(self):
        src = (b'[preset.0]\nn ame="My Phone"\nplat form="Android"\nrun nable=true ; keep\n'
               b'[preset.1]\nplatform="Windows Desktop"\nrun nable=true')
        self.path.write_bytes(src)
        with self.scope():
            self.assertEqual(self.path.read_bytes(),src.replace(b'true ;',b'false ;'))
        self.assertEqual(self.path.read_bytes(),src)

    def test_adjacent_entries(self):
        for other in ('Other="other"', 'Other=true ', 'Other="other"\r', 'n=12 ', '#tag=1 ',
                      'n=-3.5e+2 ', 'Other=&"s"', 'a=Array[String](["]",";","Android="])',
                      'a={"Android":"Phone", "v":[Vector2(1,2)]} ', 'a=PackedStringArray() '):
            with self.subTest(other=other):
                entry = b'Android="Phone"'
                prefix = b'\xef\xbb\xbf[runnable_presets] '+other.encode()
                tail = (b' Next="Keep" ; Android="fake"\r\n[preset.0] name="Phone"'
                        b'platform="Android" runnable=true [preset.1] platform="Windows Desktop" runnable=true')
                data = prefix+entry+tail
                expected = prefix+tail.replace(b'true',b'false',1)
                self.path.write_bytes(data)
                self.assertEqual(preview(self.root)['action'],'planned')
                with self.scope():
                    self.assertEqual(self.path.read_bytes(),expected)
                    self.assertEqual(detached(expected),expected)
                self.assertEqual(self.path.read_bytes(),data)
                self.assertTrue(self.info['restored'])

    def test_comment_before_binding_value(self):
        comment = b' ; keep Android="fake"\r\n '
        data = ACTIVE.replace(b'Android=',b'Android='+comment)
        self.assertEqual(detached(data),b'[runnable_presets]\n'+comment+b'\n'+ANDROID)

    def test_section_whitespace(self):
        for pad in (' ', '\t', '\u00a0', '\u2002', '\u2028'):
            for section in ('runnable_presets','preset.0'):
                with self.subTest(pad=pad,section=section):
                    data = ACTIVE.replace(section.encode(),(pad+section+pad).encode())
                    expected = data.replace(b'Android="Phone"',b'') if pad in ' \t' else data
                    self.assertEqual(detached(data),expected)

    def test_exponent_boundary(self):
        for number in (b'1e',b'1E-',b'-2.5e+',b'3.e',b'1e0',b'-1.0E-2'):
            with self.subTest(number=number):
                prefix = b'[runnable_presets]\r\nOther='+number
                suffix = b'2a=42 ; keep\r\n'+ANDROID
                data = prefix+b'Android="Phone"'+suffix
                self.path.write_bytes(data)
                self.assertEqual(preview(self.root)['action'],'planned')
                with self.scope():
                    self.assertEqual(self.path.read_bytes(),prefix+b' '+suffix)
                self.assertEqual(self.path.read_bytes(),data)
        for prefix in (b'1 e',b'1e0e',b'1E-2E+'):
            data = ACTIVE.replace(b'Android=',b'Other='+prefix+b'Android=')
            self.assertEqual(detached(data),data)
        with self.assertRaises(ValueError):
            detached(BINDING+b'Other=1eAndroid="Other"\n'+ANDROID)

    def test_section_bom(self):
        bom = b'\xef\xbb\xbf'
        for section in (b'runnable_presets',b'preset.0'):
            for prefix,active in [(bom,True),(bom+b' \t',True),(b' '+bom,False),(bom+bom,False)]:
                with self.subTest(section=section,prefix=prefix):
                    data = bom+ACTIVE.replace(b'['+section,b'['+prefix+section)
                    self.assertEqual(detached(data),data.replace(b'Android="Phone"',b'') if active else data)
        legacy = ANDROID.replace(b'[',b'['+bom)+b'runnable=true'
        self.assertEqual(detached(legacy),legacy.replace(b'true',b'false'))
        with self.assertRaises(ValueError):
            detached(ACTIVE+b'['+bom+b'runnable_presets]\nAndroid="Other"')

    def test_detach_keeps_record_boundary(self):
        for suffix in (b'2a',b'e2x',b'2',b'0.1',b'2d'):
            with self.subTest(suffix=suffix):
                data = BINDING.replace(b'Android="Phone"',b'Other=1Android="Phone"'+suffix+b'=42')+ANDROID
                self.path.write_bytes(data)
                with self.scope():
                    result = self.path.read_bytes()
                    self.assertEqual(result,data.replace(b'Android="Phone"',b' '))
                    self.assertEqual(detached(result),result)
                self.assertEqual(self.path.read_bytes(),data)
                self.assertTrue(self.info['restored'])

    def test_closing_punctuation_in_keys(self):
        for key in (b')value',b'}value'):
            for binding in (b'',BINDING):
                with self.subTest(key=key,binding=binding):
                    data = binding+ANDROID+b'[preset.0.options]\n'+key+b'=42\n'
                    self.assertEqual(detached(data),data.replace(b'Android="Phone"',b''))
        for suffix in (b'x=1)',b'x=1}',b'x=(1]',b'x=[1)',b'x={1:2]'):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                detached(ACTIVE+suffix)

    def test_square_brackets_in_bare_keys(self):
        from quality_presets import records
        for key in (']k','k[more','k[more]','k[',']','"]k"','"k[more"'):
            with self.subTest(key=key):
                entry = key+'=42'
                self.assertEqual([(r.key,r.raw) for r in records(entry)],[(key.strip('"'),'42')])
                for binding in (b'',BINDING):
                    data = binding+ANDROID+b'[preset.0.options]\n'+entry.encode()+b'\n'
                    self.path.write_bytes(data)
                    with self.scope():
                        self.assertEqual(self.path.read_bytes(),data.replace(b'Android="Phone"',b''))
                    self.assertEqual(self.path.read_bytes(),data)

    def test_bracket_section_boundary(self):
        from quality_presets import records
        for text,section,key in [('x=1]k=42','first',']k'), ('x=1[other]k=42','other','k'),
                                 ('x=1]\n[other]\nk=42','first','][other]k'),
                                 ('k[other]more=42','first','k[other]more')]:
            with self.subTest(text=text):
                last = list(records('[first]'+text))[-1]
                self.assertEqual((last.section,last.key,last.raw),(section,key,'42'))
        for data in (b'x=1]',b'k[more',b'[missing',b'x=[1}',b']k=',b'k[more=]'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                detached(ACTIVE+data)

    def test_unicode_binding_matches_file_bytes(self):
        for encoded,decoded in [(r'A\u00c3\u00a9B','AéB'),(r'A\U0000C3\U0000A9B','AéB'),
                                (r'А\u00f0\u009f\u0098\u0081Б','А😁Б'),
                                (r'\\u00c3',r'\u005cu00c3'),('\ufeffTest','Test')]:
            for left,right in [(encoded,decoded),(decoded,encoded)]:
                for prefix in ('','&'):
                    with self.subTest(left=left,right=right,prefix=prefix):
                        binding = ('Android='+prefix+'"'+left+'"').encode()
                        data = BINDING.replace(b'Android="Phone"',binding)+ANDROID.replace(b'Phone',right.encode())
                        expected = data.replace(binding,b'')
                        self.path.write_bytes(data)
                        self.assertEqual(preview(self.root)['action'],'planned')
                        with self.scope():
                            self.assertEqual(self.path.read_bytes(),expected)
                        self.assertEqual(self.path.read_bytes(),data)
                        self.assertTrue(self.info['restored'])

    def test_unicode_nonmatch_and_duplicate(self):
        binding = BINDING.replace(b'Phone',br'A\u00c3\u00a9B')
        other = ANDROID.replace(b'Phone','AÃ©B'.encode())
        self.assertEqual(detached(binding+other),binding+other)
        second = ANDROID.replace(b'preset.0',b'preset.1').replace(b'Phone',br'A\u00c3\u00a9B')
        with self.assertRaises(ValueError):
            detached(binding+ANDROID.replace(b'Phone','AéB'.encode())+second)

    def test_unicode_errors_block_before_write(self):
        for bad in (br'\u0000',br'\U000000',br'\u00e9',br'\u00c0\u0080',br'\u0410',
                    br'\U01F601',br'\ud83d\ude01',br'\ud800',br'\u00ed\u00a0\u0080'):
            for old in (b'Phone', b'Android='):
                with self.subTest(bad=bad,field=old):
                    data = ACTIVE.replace(old,b'A'+bad+b'B' if old==b'Phone' else b'"'+bad+b'"=')
                    self.path.write_bytes(data)
                    with self.assertRaisesRegex(ValueError,'Ambiguous ConfigFile record'):
                        preview(self.root)
                    with patch.object(Path,'write_bytes') as write, self.assertRaises(ValueError):
                        with self.scope():
                            self.fail('editor started')
                    write.assert_not_called()
                    self.assertEqual(self.path.read_bytes(),data)

    def test_configfile_subset_rejects_ambiguous_input(self):
        cases = [ANDROID+b'[preset.0.options]\nk;more=42\n',
                 ACTIVE.replace(b'Android=',br'"And\x72oid"=')]
        for escape in (br'\a',br'\v',br'\?',b"\\'",br'\x01',br'\0',br'\e'):
            cases.append(ACTIVE.replace(b'Phone',b'A'+escape+b'B'))
        for data in cases:
            self.path.write_bytes(data)
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    preview(self.root)
                with self.assertRaises(ValueError), self.scope():
                    self.fail('unsupported syntax reached the editor')
                self.assertEqual(self.path.read_bytes(),data)

    def test_configfile_subset_supported_spellings(self):
        for name in (b'A?B',b"A'B",br'A\\aB',br'A\u003fB',br'A\U00003fB'):
            with self.subTest(name=name):
                options = b'[preset.0.options]\n"k;more"=42 ; keep\n'
                data = ACTIVE.replace(b'Phone',name)+options
                self.assertEqual(detached(data),b'[runnable_presets]\n\n'+ANDROID.replace(b'Phone',name)+options)

    def test_ambiguous_adjacent_records(self):
        for text in ('[runnable_presets]Android="Phone" And roid="Other"',
                     '[preset.0]platform="Android" name="Phone" runnable=true runnable=false',
                     '[runnable_presets]Other="missing end Android="Phone"',
                     '[runnable_presets]Other=Array[int]([1,2] Android="Phone"',
                     '[runnable_presets]Other=unparsed Android="Phone"'):
            data = text.encode()
            self.path.write_bytes(data)
            with self.subTest(text=text), self.assertRaises(ValueError), self.scope():
                self.fail('unexpected editor call')
            self.assertEqual(self.path.read_bytes(),data)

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
