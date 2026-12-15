"""Offline static inspection fixtures. Author: Dmitry Osin."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).with_name('dotnet_doctor.py')
XML = '''<Project Sdk="Godot.NET.Sdk/4.8.0">
<PropertyGroup><Nullable>enable</Nullable><TargetFramework>net10.0</TargetFramework></PropertyGroup>
</Project>'''


class DoctorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.xml = self.root/'Atlas.csproj'
        self.xml.write_text(XML)
        self.config = self.root/'project.godot'
        self.config.write_text('config/features=PackedStringArray("4.8", "C#")\n[dotnet]\nproject/assembly_name="Atlas"')
        self.source = self.root/'Atlas.cs'
        self.source.write_text('class Atlas {}')

    def check_cli(self, status, *args):
        p = subprocess.run([sys.executable,str(TOOL),'--project',str(self.root),*args],
                           capture_output=True,text=True)
        self.assertEqual(p.returncode,status,p.stdout+p.stderr)
        return json.loads(p.stdout)

    def test_match(self):
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        data = self.check_cli(0,'--godot-version','4.8.stable.mono.official.6b1d9928d','--sdk-version','10.0.405')
        self.assertEqual(data['warnings'],[])
        self.assertEqual(data['build'],'not_run')
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_wrong_versions(self):
        data = self.check_cli(1,'--godot-version','4.7.stable.official.x','--sdk-version','9.0.1')
        self.assertEqual(set(data['errors']),{'sdk_older_than_target','expected_dotnet_editor'})
        self.assertIn('editor_sdk_series_differ',data['warnings'])

    def test_assembly(self):
        self.xml.rename(self.root/'Wrong.csproj')
        self.assertEqual(self.check_cli(1)['errors'],['assembly_name_mismatch'])

    def test_no_project(self):
        self.xml.unlink()
        self.assertIn('missing_root_csproj',self.check_cli(1)['errors'])
        self.source.unlink()
        self.config.write_text('[dotnet]\nproject/assembly_name="Atlas"')
        self.assertEqual(self.check_cli(0)['kind'],'no_managed_project')

    def test_select(self):
        (self.root/'More.csproj').write_text(XML)
        self.assertIn('specify_csproj',self.check_cli(2)['errors'])
        self.check_cli(0,'--csproj','Atlas.csproj')
        self.check_cli(2,'--csproj','../Atlas.csproj')

    def test_parse(self):
        self.xml.write_text('<Project>')
        self.assertIn('ParseError',self.check_cli(2)['errors'])
        self.config.unlink()
        self.check_cli(2)

    def test_sibling(self):
        game = self.root/'Game'
        game.mkdir()
        self.source.rename(game/self.source.name)
        self.config.rename(game/self.config.name)
        extra = '<ItemGroup><ProjectReference Include="../Core/Atlas.Core.csproj" /></ItemGroup>'
        (game/self.xml.name).write_text(XML.replace('</Project>',extra+'</Project>'))
        self.root = game
        self.assertIn('missing_project_reference',self.check_cli(1)['errors'])
        (game.parent/'Core').mkdir()
        (game.parent/'Core/Atlas.Core.csproj').write_text('<Project />')
        self.assertEqual(self.check_cli(0)['project_references'],['present'])

    def test_computed_reference(self):
        extra = '<ItemGroup><ProjectReference Include="$(Common)/Lib.csproj" /></ItemGroup>'
        self.xml.write_text(XML.replace('</Project>',extra+'</Project>'))
        self.assertIn('review_project_references',self.check_cli(0)['warnings'])

    def test_platform(self):
        extra = '<PropertyGroup Condition="x"><TargetFramework>net10.0-android</TargetFramework></PropertyGroup>'
        self.xml.write_text(XML.replace('</Project>',extra+'</Project>'))
        data = self.check_cli(0)
        self.assertIn('review_msbuild_conditions',data['warnings'])
        self.assertEqual(data['managed']['targets'],['net10.0'])
        self.assertEqual(data['android_export'],'not_run')

    def test_generated(self):
        self.source.unlink()
        generated = self.root/'.godot/mono'
        generated.mkdir(parents=True)
        (generated/'Temp.cs').write_text('class Temp {}')
        self.assertIn('no_local_csharp',self.check_cli(0)['warnings'])


if __name__ == '__main__':
    unittest.main()
