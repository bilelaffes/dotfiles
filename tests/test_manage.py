import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import types
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('manage', Path(__file__).parents[1] / 'scripts/manage.py')
manage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(manage)


class FakeTools:
    def __init__(self):
        self.formulae = set()
        self.prefix = '/fake/homebrew'
        self.casks = set()
        self.extensions = set()
        self.calls = []
        self.fail_install = False
        self.fail_inventory_after_install = False
        self.inventory_broken = False
        self.fail_remove = False

    def __call__(self, command, **kwargs):
        command = [str(value) for value in command]
        self.calls.append((command, kwargs))
        name = Path(command[0]).name
        if name == 'brew':
            if command[1:] == ['--prefix']:
                return subprocess.CompletedProcess(command, 0, self.prefix + '\n', '')
            category = self.casks if '--cask' in command else self.formulae
            if command[1] == 'list':
                if self.inventory_broken:
                    raise subprocess.CalledProcessError(1, command, stderr='inventory unavailable')
                return subprocess.CompletedProcess(command, 0, '\n'.join(sorted(category)), '')
            token = command[-1].rsplit('/', 1)[-1]
            if command[1] == 'install':
                category.add(token)
                if self.fail_inventory_after_install:
                    self.inventory_broken = True
                if self.fail_install:
                    raise subprocess.CalledProcessError(1, command, stderr='post-install failed')
            if command[1] == 'uninstall':
                if self.fail_remove:
                    raise subprocess.CalledProcessError(1, command, stderr='required by another package')
                category.discard(token)
        elif name == 'code':
            if command[1] == '--list-extensions':
                return subprocess.CompletedProcess(command, 0, '\n'.join(sorted(self.extensions)), '')
            if command[1] == '--install-extension':
                self.extensions.add(command[2])
            elif command[1] == '--uninstall-extension':
                self.extensions.discard(command[2])
        else:
            raise AssertionError('Unexpected command: ' + repr(command))
        return subprocess.CompletedProcess(command, 0, '', '')


class BaseFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / 'repo'
        self.home = self.root / 'home'
        self.home.mkdir()
        for source, _ in manage.FILE_MAP:
            source = self.repo / source
            source.parent.mkdir(parents=True, exist_ok=True)
            if source.name == 'config' and source.parent.name == 'shell':
                source.mkdir()
                (source / 'test.bash').write_text('true\n')
            else:
                source.write_text('# portable config\n')
        (self.repo / 'vscode').mkdir()
        (self.repo / 'vscode/settings.json').write_text('{}\n')
        (self.repo / 'vscode/keybindings.json').write_text('[]\n')
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stderr = contextlib.redirect_stderr(io.StringIO())
        self.stdout.__enter__()
        self.stderr.__enter__()
        self.addCleanup(self.stdout.__exit__, None, None, None)
        self.addCleanup(self.stderr.__exit__, None, None, None)

    def manager(self, **kwargs):
        return manage.Manager(self.repo, self.home, **kwargs)


class LifecycleTests(BaseFixture):
    def test_backup_round_trip_preserves_files_dirs_and_symlinks(self):
        (self.home / '.bashrc').write_text('original shell\n')
        (self.home / '.bash_profile').symlink_to('missing-original-profile')
        directory = self.home / '.config/personal-shell'
        directory.mkdir(parents=True)
        (directory / 'private').write_text('original contents')
        manager = self.manager()
        with manager.locked():
            for source, target in manage.FILE_MAP:
                manager.link(source, target)
            self.assertTrue((self.home / '.bashrc').is_symlink())
            self.assertEqual(len(manager.state['files']), len(manage.FILE_MAP))
            manager.restore_configs()
        self.assertEqual((self.home / '.bashrc').read_text(), 'original shell\n')
        self.assertEqual(os.readlink(self.home / '.bash_profile'), 'missing-original-profile')
        self.assertEqual((directory / 'private').read_text(), 'original contents')
        self.assertFalse(manage.exists(self.home / '.inputrc'))
        self.assertFalse(manager.state['files'])
        self.assertEqual(manager.state_file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(manager.directory.stat().st_mode & 0o777, 0o700)

    def test_repeated_install_keeps_first_backup(self):
        target = self.home / '.bashrc'
        target.write_text('original')
        first = self.manager()
        with first.locked():
            first.link('shell/bashrc', '.bashrc')
            backup = first.state['files'][str(target)]['backup']
        second = self.manager()
        with second.locked():
            second.link('shell/bashrc', '.bashrc')
            self.assertEqual(second.state['files'][str(target)]['backup'], backup)
            second.restore_configs()
        self.assertEqual(target.read_text(), 'original')

    def test_preexisting_identical_link_not_adopted(self):
        target = self.home / '.bashrc'
        target.symlink_to(self.repo / 'shell/bashrc')
        manager = self.manager()
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')
            manager.restore_configs()
        self.assertTrue(target.is_symlink())
        self.assertFalse(manager.state['files'])

    def test_replaced_target_protected_and_backup_retained(self):
        target = self.home / '.bashrc'
        target.write_text('original')
        manager = self.manager()
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')
            target.rename(self.home / '.bashrc.moved')
            target.write_text('new user configuration')
            manager.link('shell/bashrc', '.bashrc')
            manager.restore_configs()
            self.assertEqual(target.read_text(), 'new user configuration')
            self.assertTrue((self.home / '.bashrc.moved').is_symlink())
            self.assertEqual(Path(manager.state['files'][str(target)]['backup']).read_text(), 'original')
            self.assertEqual(len(manager.problems), 2)

    def test_changed_link_protected(self):
        target = self.home / '.bashrc'
        manager = self.manager()
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')
            target.unlink()
            target.symlink_to('some-other-file')
            manager.restore_configs()
        self.assertEqual(os.readlink(target), 'some-other-file')
        self.assertIn(str(target), manager.state['files'])

    def test_dry_run_no_files_created_or_changed(self):
        target = self.home / '.bashrc'
        target.write_text('untouched')
        before = sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*'))
        manager = self.manager(dry_run=True)
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')
            manager.link('shell/inputrc', '.inputrc')
        self.assertEqual(target.read_text(), 'untouched')
        self.assertEqual(before, sorted(str(p.relative_to(self.home)) for p in self.home.rglob('*')))

    def test_interrupted_install_after_backup_can_resume(self):
        target = self.home / '.bashrc'
        target.write_text('original')
        first = self.manager()
        with first.locked(), mock.patch.object(manage.os, 'symlink', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                first.link('shell/bashrc', '.bashrc')
        self.assertFalse(manage.exists(target))
        second = self.manager()
        with second.locked():
            second.link('shell/bashrc', '.bashrc')
            second.restore_configs()
        self.assertEqual(target.read_text(), 'original')

    def test_interrupted_install_before_backup_can_uninstall(self):
        target = self.home / '.bashrc'
        target.write_text('original')
        first = self.manager()
        actual_replace = manage.os.replace
        def interrupted(source, destination):
            if Path(source) == target:
                raise OSError('interrupted')
            return actual_replace(source, destination)
        with first.locked(), mock.patch.object(manage.os, 'replace', side_effect=interrupted):
            with self.assertRaises(OSError):
                first.link('shell/bashrc', '.bashrc')
        second = self.manager()
        with second.locked():
            second.restore_configs()
        self.assertEqual(target.read_text(), 'original')
        self.assertFalse(second.state['files'])

    def test_interrupted_restore_can_resume(self):
        target = self.home / '.bashrc'
        target.write_text('original')
        manager = self.manager()
        actual_replace = manage.os.replace
        def interrupted(source, destination):
            if Path(destination) == target:
                raise OSError('interrupted')
            return actual_replace(source, destination)
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')
            with mock.patch.object(manage.os, 'replace', side_effect=interrupted):
                with self.assertRaises(OSError):
                    manager.restore_configs()
        again = self.manager()
        with again.locked():
            again.restore_configs()
        self.assertEqual(target.read_text(), 'original')
        self.assertFalse(again.state['files'])

    def test_second_operation_is_locked_out(self):
        with self.manager().locked():
            with self.assertRaises(RuntimeError):
                with self.manager().locked():
                    self.fail('Acquired concurrent lock')

    def test_state_symlink_rejected_without_chmod_or_writes(self):
        other = self.root / 'other'
        other.mkdir(mode=0o755)
        state_parent = self.home / '.local/state'
        state_parent.mkdir(parents=True)
        (state_parent / 'dotfiles').symlink_to(other, target_is_directory=True)
        with self.assertRaises(RuntimeError):
            with self.manager().locked():
                pass
        self.assertEqual(other.stat().st_mode & 0o777, 0o755)
        self.assertFalse(list(other.iterdir()))

    def test_backup_directory_symlink_rejected(self):
        manager = self.manager()
        manager.directory.mkdir(parents=True)
        other = self.root / 'other'
        other.mkdir()
        (manager.directory / 'backups').symlink_to(other)
        with self.assertRaises(RuntimeError):
            with manager.locked():
                pass

    @unittest.skipUnless(shutil.which('git'), 'Git required')
    def test_git_identity_and_later_edits_preserved(self):
        target = self.home / '.gitconfig'
        original = '[user]\n\tname = Local Person\n\temail = local@example.test\n'
        target.write_text(original)
        manager = self.manager()
        with manager.locked():
            manager.git_include()
            manager.git_include()
            target.write_text(target.read_text() + '[alias]\n\tst = status\n')
            manager.remove_git_include()
        self.assertEqual(target.read_text(), original + '[alias]\n\tst = status\n')

    @unittest.skipUnless(shutil.which('git'), 'Git required')
    def test_preexisting_git_include_not_adopted(self):
        target = self.home / '.gitconfig'
        original = '[include]\n\tpath = ~/.config/personal-git/config\n[user]\n\tname = Personal\n'
        target.write_text(original)
        manager = self.manager()
        with manager.locked():
            manager.git_include()
            self.assertNotIn('git_include', manager.state)
            manager.remove_git_include()
        self.assertEqual(target.read_text(), original)

    @unittest.skipUnless(shutil.which('git'), 'Git required')
    def test_interrupted_git_write_can_resume(self):
        target = self.home / '.gitconfig'
        target.write_text('[user]\n\tname = Original\n')
        manager = self.manager()
        with manager.locked(), mock.patch.object(manager, 'write_git_config', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                manager.git_include()
        again = self.manager()
        with again.locked():
            again.git_include()
            self.assertIn('# BEGIN personal-dotfiles', target.read_text())
            again.remove_git_include()
        self.assertEqual(target.read_text(), '[user]\n\tname = Original\n')

    def test_vscode_restores_original_files_after_skipped_uninstall(self):
        for system, location in [('Darwin', 'Library/Application Support/Code/User'),
                                 ('Linux', '.config/Code/User')]:
            with self.subTest(system=system), mock.patch.object(manage.platform, 'system', return_value=system):
                directory = self.home / location
                directory.mkdir(parents=True)
                originals = {'settings.json': b'{"editor.fontSize": 14}\n',
                             'keybindings.json': b'// personal shortcuts\r\n[]\r\n'}
                for name, content in originals.items():
                    (directory / name).write_bytes(content)
                manager = self.manager()
                with manager.locked():
                    manager.configs()
                skipped = self.manager(no_vscode=True)
                with skipped.locked():
                    skipped.restore_configs()
                for name in originals:
                    self.assertTrue((directory / name).is_symlink())
                    self.assertEqual((directory / name).resolve(), self.repo / 'vscode' / name)
                restore = self.manager()
                with restore.locked():
                    restore.restore_configs()
                for name, content in originals.items():
                    self.assertFalse((directory / name).is_symlink())
                    self.assertEqual((directory / name).read_bytes(), content)

    def test_no_vscode_install_leaves_existing_shortcuts_in_place(self):
        directory = self.home / '.config/Code/User'
        directory.mkdir(parents=True)
        bindings = directory / 'keybindings.json'
        bindings.write_text('// existing\n[]\n')
        manager = self.manager(no_vscode=True)
        with manager.locked(), mock.patch.object(manage.platform, 'system', return_value='Linux'):
            manager.configs()
            self.assertFalse((directory / 'settings.json').exists())
            self.assertFalse(bindings.is_symlink())
            self.assertEqual(bindings.read_text(), '// existing\n[]\n')

    def test_linux_vscode_settings_use_config_directory(self):
        manager = self.manager()
        with manager.locked(), mock.patch.object(manage.platform, 'system', return_value='Linux'):
            manager.configs()
            self.assertTrue((self.home / '.config/Code/User/settings.json').is_symlink())
            bindings = self.home / '.config/Code/User/keybindings.json'
            self.assertTrue(bindings.is_symlink())
            self.assertFalse((self.home / 'Library').exists())
            manager.restore_configs()
            self.assertFalse(manage.exists(bindings))

    def test_wrappers_preserve_homebrew_already_in_path(self):
        binaries = self.root / 'bin'
        binaries.mkdir()
        brew = binaries / 'brew'
        brew.write_text('#!/bin/sh\nexit 0\n')
        brew.chmod(0o700)
        python = binaries / 'python3'
        python.write_text('#!/bin/sh\ncommand -v brew\n')
        python.chmod(0o700)
        for wrapper in ('install.sh', 'clean.sh'):
            with self.subTest(wrapper=wrapper):
                result = subprocess.run(
                    ['/bin/bash', str(Path(__file__).parents[1] / wrapper), '--help'],
                    env={**os.environ, 'PATH': str(binaries) + ':/usr/bin:/bin'},
                    text=True, capture_output=True, check=True)
                self.assertEqual(result.stdout.strip(), str(brew))

    def test_alternate_home_rejects_tool_actions(self):
        with self.assertRaises(SystemExit) as result:
            manage.main(['--target-home', str(self.home)])
        self.assertEqual(result.exception.code, 2)


class ToolsFixture(BaseFixture):
    def setUp(self):
        super().setUp()
        # Package ownership tests must never discover binaries from the host.
        # HOME remains untouched; Manager receives the isolated home explicitly.
        self.command_bin = self.root / 'commands'
        self.command_bin.mkdir()
        path_patch = mock.patch.dict(os.environ, {'PATH': str(self.command_bin)})
        path_patch.start()
        self.addCleanup(path_patch.stop)
        self.fake = FakeTools()
        self.manager_instance = self.manager(runner=self.fake)
        self.manager_instance.brew = '/fake/brew'
        self.manager_instance.code = '/fake/code'

    def executable(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\nexit 0\n')
        path.chmod(0o700)
        return path


class OwnershipTests(ToolsFixture):
    def test_linux_without_code_skips_casks_and_warns_about_extensions(self):
        manifest = {'formulae': [], 'casks': ['visual-studio-code'],
                    'vscode_extensions': ['new.extension']}
        (self.repo / 'packages.json').write_text(json.dumps(manifest))
        manager = self.manager_instance
        manager.code = None
        rust = types.SimpleNamespace(setup=lambda *args, **kwargs: 'Rust test stub')
        with manager.locked(), mock.patch.object(manage.platform, 'system', return_value='Linux'), \
                mock.patch.object(manage.shutil, 'which', return_value=None), \
                mock.patch.dict('sys.modules', {'rust_setup': rust}):
            manager.install_tools()
        self.assertTrue(all(call[0][1:] == ['--prefix'] for call in self.fake.calls))
        self.assertFalse(manager.state['tools']['casks'])
        self.assertEqual(len(manager.problems), 1)
        self.assertIn('extensions are skipped', manager.problems[0])

    def test_linux_with_code_installs_extensions_but_no_casks(self):
        manifest = {'formulae': [], 'casks': ['visual-studio-code'],
                    'vscode_extensions': ['new.extension']}
        (self.repo / 'packages.json').write_text(json.dumps(manifest))
        manager = self.manager_instance
        rust = types.SimpleNamespace(setup=lambda *args, **kwargs: 'Rust test stub')
        with manager.locked(), mock.patch.object(manage.platform, 'system', return_value='Linux'), \
                mock.patch.object(manage.shutil, 'which', return_value='/fake/code'), \
                mock.patch.dict('sys.modules', {'rust_setup': rust}):
            manager.install_tools()
        self.assertFalse(self.fake.casks)
        self.assertEqual(self.fake.extensions, {'new.extension'})
        self.assertEqual(manager.state['tools']['extensions'], ['new.extension'])
        self.assertFalse(manager.problems)

    def test_changed_brew_provider_refuses_purge_and_preserves_other_installation(self):
        manager = self.manager_instance
        self.fake.prefix = '/fake/brew-a'
        target = self.home / '.bashrc'
        target.write_text('original shell')
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            manager.link('shell/bashrc', '.bashrc')
        other = FakeTools()
        other.prefix = '/fake/brew-b'
        other.formulae = {'fzf'}
        again = self.manager(runner=other)
        again.brew = '/different/bin/brew'
        rust = types.SimpleNamespace(purge=mock.Mock(side_effect=AssertionError('Must not purge Rust')))
        with again.locked(), mock.patch.dict('sys.modules', {'rust_setup': rust}):
            again.restore_configs()
            self.assertEqual(target.read_text(), 'original shell')
            with self.assertRaisesRegex(RuntimeError, 'Homebrew installation changed'):
                again.purge_tools()
            self.assertEqual(again.state['tools']['formulae'], ['fzf'])
        self.assertEqual(other.formulae, {'fzf'})
        self.assertTrue(all(call[0][1:] == ['--prefix'] for call in other.calls))
        rust.purge.assert_not_called()

    def test_changed_brew_provider_refuses_install_resume(self):
        manager = self.manager_instance
        self.fake.prefix = '/fake/brew-a'
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            self.fake.prefix = '/fake/brew-b'
            self.fake.calls.clear()
            with self.assertRaisesRegex(RuntimeError, 'Homebrew installation changed'):
                manager.add_tools('formulae', ['k9s'])
        self.assertNotIn('k9s', self.fake.formulae)
        self.assertTrue(all(call[0][1:] == ['--prefix'] for call in self.fake.calls))

    def test_equivalent_prefix_accepts_changed_executable_alias(self):
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
        again = self.manager(runner=self.fake)
        again.brew = '/another/alias/bin/brew'
        with again.locked():
            again.purge_tools()
        self.assertFalse(self.fake.formulae)
        self.assertFalse(again.state['tools']['formulae'])

    def test_unrecorded_provider_never_claims_existing_ownership(self):
        manager = self.manager_instance
        self.fake.formulae = {'fzf'}
        with manager.locked():
            manager.state['tools']['formulae'] = ['fzf']
            with self.assertRaisesRegex(RuntimeError, 'no recorded provider'):
                manager.purge_tools()
        self.assertEqual(self.fake.formulae, {'fzf'})

    def test_only_new_roots_and_extensions_are_owned(self):
        self.fake.formulae = {'git', 'terraform', 'preexisting-dependency'}
        self.fake.extensions = {'existing.extension'}
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['git', 'hashicorp/tap/terraform', 'fzf'])
            manager.add_tools('extensions', ['existing.extension', 'New.Extension'])
            self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
            self.assertEqual(manager.state['tools']['extensions'], ['new.extension'])
            manager.purge_tools()
        self.assertEqual(self.fake.formulae, {'git', 'terraform', 'preexisting-dependency'})
        self.assertEqual(self.fake.extensions, {'existing.extension'})
        self.assertFalse(manager.state['tools']['formulae'])
        self.assertFalse(manager.state['tools']['extensions'])

    def test_failed_install_retains_successfully_added_root(self):
        self.fake.fail_install = True
        manager = self.manager_instance
        with manager.locked():
            with self.assertRaises(subprocess.CalledProcessError):
                manager.add_tools('formulae', ['hashicorp/tap/terraform'])
            self.assertEqual(manager.state['tools']['formulae'], ['hashicorp/tap/terraform'])
            self.assertEqual(manager.state['tools']['pending'], [])
        stored = json.loads(manager.state_file.read_text())
        self.assertEqual(stored['tools']['formulae'], ['hashicorp/tap/terraform'])

    def test_failed_inventory_retains_pending_journal_and_recovers(self):
        self.fake.fail_inventory_after_install = True
        manager = self.manager_instance
        with manager.locked():
            with self.assertRaises(subprocess.CalledProcessError):
                manager.add_tools('formulae', ['fzf'])
            self.assertEqual(manager.state['tools']['pending'], [{'category': 'formulae', 'name': 'fzf'}])
            self.fake.inventory_broken = False
            manager.reconcile(['formulae'])
            self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
            self.assertEqual(manager.state['tools']['pending'], [])

    def test_dependency_conflict_retains_package_ownership(self):
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            self.fake.fail_remove = True
            manager.purge_tools()
            self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
            self.assertIn('fzf', self.fake.formulae)
            self.assertTrue(manager.problems)

    def test_dry_run_never_calls_install_or_uninstall(self):
        manager = self.manager_instance
        manager.dry_run = True
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            manager.add_tools('extensions', ['new.extension'])
            manager.state['tools']['formulae'] = ['git']
            self.fake.formulae.add('git')
            manager.purge_tools()
        self.assertTrue(all('install' not in call[0] and 'uninstall' not in call[0]
                            and '--install-extension' not in call[0] for call in self.fake.calls))
        self.assertFalse(manager.directory.exists())

    def test_no_vscode_keeps_owned_cask_and_extension(self):
        manager = self.manager_instance
        manager.no_vscode = True
        self.fake.casks = {'visual-studio-code'}
        self.fake.extensions = {'existing.extension'}
        with manager.locked(), mock.patch.object(manage.platform, 'system', return_value='Darwin'):
            manager.verify_brew_provider(initialize=True)
            manager.state['tools']['casks'] = ['visual-studio-code']
            manager.state['tools']['extensions'] = ['existing.extension']
            manager.purge_tools()
        self.assertEqual(self.fake.casks, {'visual-studio-code'})
        self.assertEqual(self.fake.extensions, {'existing.extension'})

    def test_existing_unmanaged_vscode_app_is_not_adopted(self):
        app = self.home / 'Applications/Visual Studio Code.app'
        app.mkdir(parents=True)
        manager = self.manager_instance
        manager.code = None
        with manager.locked():
            manager.add_tools('casks', ['visual-studio-code'])
        self.assertFalse(manager.state['tools']['casks'])
        self.assertFalse(self.fake.casks)


class ExternalToolsTests(ToolsFixture):
    def test_external_code_cli_is_enough_to_skip_the_cask(self):
        code = self.executable(self.home / '.local/bin/code')
        manager = self.manager(runner=self.fake)
        manager.brew = '/fake/brew'
        self.assertEqual(manager.code, str(code))
        with manager.locked(), mock.patch.object(Path, 'exists', return_value=False):
            manager.add_tools('casks', ['visual-studio-code'])
        self.assertFalse(manager.state['tools']['casks'])
        self.assertFalse(self.fake.casks)

    def test_external_rust_outside_path_is_not_reinstalled(self):
        rustc = self.executable(self.home / '.local/bin/rustc')
        (self.repo / 'packages.json').write_text('{}')
        spec = importlib.util.spec_from_file_location('rust_setup', Path(SPEC.origin).with_name('rust_setup.py'))
        rust = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rust)
        manager = self.manager_instance
        manager.no_vscode = True
        with manager.locked(), mock.patch.dict('sys.modules', {'rust_setup': rust}), \
                mock.patch.dict(os.environ, {'CARGO_HOME': '', 'RUSTUP_HOME': ''}):
            manager.install_tools()
        self.assertNotIn('rust', manager.state)
        self.assertFalse((self.home / '.local/share/dotfiles/rust').exists())
        self.assertTrue(rustc.is_file())

    def test_only_compatible_external_versions_satisfy_shell_helm_and_yq(self):
        manager = self.manager_instance
        compatible = {'bash': 'GNU bash, version 5.3.20(1)-release',
                      'helm': 'v3.19.5+g4a19a5b',
                      'yq': 'yq (https://github.com/mikefarah/yq/) version v4.54.1'}
        incompatible = {'bash': 'GNU bash, version 3.2.57(1)-release',
                        'helm': 'v4.0.0', 'yq': 'yq 4.0.0'}
        requested = ['bash', 'helm@3', 'yq']
        with manager.locked():
            for versions in (compatible, incompatible):
                for command, output in versions.items():
                    binary = self.executable(self.command_bin / command)
                    binary.write_text(f"#!/bin/sh\necho '{output}'\n")
                manager.add_tools('formulae', requested)
                self.assertEqual(self.fake.formulae, set() if versions == compatible else set(requested))

    def test_compose_plugin_is_sufficient_without_standalone_binary(self):
        docker = self.executable(self.command_bin / 'docker')
        docker.write_text('#!/bin/sh\n[ "$*" = "compose version --short" ] || exit 1\necho 2.40.0\n')
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['docker', 'docker-compose'])
            self.assertEqual(self.fake.formulae, set())
            docker.write_text('#!/bin/sh\nexit 1\n')
            manager.add_tools('formulae', ['docker', 'docker-compose'])
            self.assertEqual(self.fake.formulae, {'docker-compose'})

    def test_completion_library_must_be_v2_and_is_not_sourced(self):
        script = self.root / 'bash_completion'
        marker = self.root / 'sourced'
        script.write_text(f"BASH_COMPLETION_VERSINFO=(\n 2 14 0\n)\n: > '{marker}'\n")
        manager = self.manager_instance
        with manager.locked(), mock.patch.object(manage, 'COMPLETION_FILES', (script,)):
            manager.add_tools('formulae', ['bash-completion@2'])
            self.assertEqual(self.fake.formulae, set())
            self.assertFalse(marker.exists())
            script.write_text('BASH_COMPLETION_VERSINFO=(1 3)\n')
            manager.add_tools('formulae', ['bash-completion@2'])
            self.assertEqual(self.fake.formulae, {'bash-completion@2'})

    def test_relative_path_entries_cannot_provide_a_fake_bash(self):
        marker = self.root / 'ran'
        binary = self.executable(self.command_bin / 'bash')
        binary.write_text(f"#!/bin/sh\n: > '{marker}'\necho 'GNU bash, version 5.3'\n")
        relative = os.path.relpath(self.command_bin)
        with mock.patch.dict(os.environ, {'PATH': relative + ':'}):
            self.assertIsNone(manage.external_tool(self.home, 'bash'))
        self.assertFalse(marker.exists())

    def test_formula_names_map_to_the_actual_external_commands(self):
        commands = {
            'kubernetes-cli': 'kubectl',
            'awscli': 'aws',
            'cilium-cli': 'cilium',
            'docker-credential-helper-ecr': 'docker-credential-ecr-login',
            'hashicorp/tap/terraform': 'terraform',
        }
        paths = [self.executable(self.command_bin / command) for command in commands.values()]
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', list(commands))
        self.assertEqual(self.fake.formulae, set())
        self.assertEqual(manager.state['tools']['formulae'], [])
        self.assertEqual(manager.state['tools']['pending'], [])
        self.assertTrue(all(path.is_file() for path in paths))
        self.assertFalse(any(call[0][1] == 'install' for call in self.fake.calls))

    def test_formula_name_alone_does_not_replace_the_actual_command(self):
        wrong_command = self.executable(self.command_bin / 'kubernetes-cli')
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['kubernetes-cli'])
        self.assertEqual(self.fake.formulae, {'kubernetes-cli'})
        self.assertEqual(manager.state['tools']['formulae'], ['kubernetes-cli'])
        self.assertTrue(wrong_command.is_file())

    def test_known_user_bin_directories_are_checked_without_being_in_path(self):
        requested = {'fzf': '.local/bin/fzf', 'gopls': 'go/bin/gopls',
                     'docker': '.docker/bin/docker'}
        files = [self.executable(self.home / relative) for relative in requested.values()]
        original_home = os.environ.get('HOME')
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', list(requested))
            manager.purge_tools()
        self.assertEqual(os.environ.get('HOME'), original_home)
        self.assertEqual(self.fake.formulae, set())
        self.assertEqual(manager.state['tools']['formulae'], [])
        self.assertTrue(all(path.is_file() for path in files))
        self.assertFalse(any(call[0][1] in ('install', 'uninstall') for call in self.fake.calls))

    def test_external_executable_symlink_is_preserved_and_not_adopted(self):
        target = self.executable(self.home / 'manual/fzf-real')
        link = self.command_bin / 'fzf'
        link.symlink_to(target)
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            self.assertEqual(self.fake.formulae, set())
            self.assertEqual(manager.state['tools']['formulae'], [])
            manager.purge_tools()
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), target)
        self.assertTrue(target.is_file())
        self.assertEqual(self.fake.formulae, set())
        self.assertEqual(manager.state['tools']['formulae'], [])

    def test_known_user_bin_directory_symlink_is_preserved(self):
        target_directory = self.home / 'toolcache'
        executable = self.executable(target_directory / 'gopls')
        link = self.home / 'go/bin'
        link.parent.mkdir(parents=True)
        link.symlink_to(target_directory, target_is_directory=True)
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['gopls'])
            self.assertEqual(self.fake.formulae, set())
            self.assertEqual(manager.state['tools']['formulae'], [])
            manager.purge_tools()
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), target_directory)
        self.assertTrue(executable.is_file())

    def test_broken_symlink_nonexecutable_and_directory_do_not_count_as_tools(self):
        (self.command_bin / 'fzf').symlink_to(self.home / 'missing-fzf')
        nonexecutable = self.command_bin / 'tree'
        nonexecutable.write_text('not executable')
        nonexecutable.chmod(0o600)
        (self.command_bin / 'jq').symlink_to(nonexecutable)
        directory = self.command_bin / 'gh'
        directory.mkdir(mode=0o700)
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf', 'tree', 'gh', 'jq'])
        self.assertEqual(self.fake.formulae, {'fzf', 'tree', 'gh', 'jq'})
        self.assertEqual(set(manager.state['tools']['formulae']), {'fzf', 'tree', 'gh', 'jq'})
        self.assertTrue((self.command_bin / 'fzf').is_symlink())
        self.assertEqual(nonexecutable.read_text(), 'not executable')
        self.assertTrue(directory.is_dir())

    def test_nonexecutable_in_known_user_bin_does_not_skip_installation(self):
        candidate = self.home / '.local/bin/fzf'
        candidate.parent.mkdir(parents=True)
        candidate.write_text('not executable')
        candidate.chmod(0o600)
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
        self.assertEqual(self.fake.formulae, {'fzf'})
        self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
        self.assertEqual(candidate.read_text(), 'not executable')

    def test_unrelated_home_directory_is_not_recursively_searched(self):
        unrelated = self.executable(self.home / 'project/fixtures/fzf')
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
        self.assertEqual(self.fake.formulae, {'fzf'})
        self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
        self.assertTrue(unrelated.is_file())

    def test_purge_removes_only_new_brew_tool_and_leaves_external_tool(self):
        external = self.executable(self.command_bin / 'fzf')
        original = external.read_bytes()
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf', 'k9s'])
            self.assertEqual(manager.state['tools']['formulae'], ['k9s'])
        again = self.manager(runner=self.fake)
        again.brew = '/fake/brew'
        with again.locked():
            again.purge_tools()
        removals = [call[0][-1] for call in self.fake.calls if call[0][1] == 'uninstall']
        self.assertEqual(removals, ['k9s'])
        self.assertEqual(self.fake.formulae, set())
        self.assertEqual(again.state['tools']['formulae'], [])
        self.assertEqual(external.read_bytes(), original)
        self.assertTrue(os.access(external, os.X_OK))

    def test_owned_brew_package_remains_owned_when_an_external_copy_appears(self):
        manager = self.manager_instance
        with manager.locked():
            manager.add_tools('formulae', ['fzf'])
            external = self.executable(self.command_bin / 'fzf')
            manager.add_tools('formulae', ['fzf'])
            self.assertEqual(manager.state['tools']['formulae'], ['fzf'])
            manager.purge_tools()
        self.assertEqual(self.fake.formulae, set())
        self.assertTrue(external.is_file())
        self.assertTrue(os.access(external, os.X_OK))

    def test_dry_run_recognizes_external_tool_without_claiming_or_writing(self):
        external = self.executable(self.home / 'go/bin/gopls')
        before = sorted(str(path.relative_to(self.home)) for path in self.home.rglob('*'))
        manager = self.manager_instance
        manager.dry_run = True
        output = io.StringIO()
        with contextlib.redirect_stdout(output), manager.locked():
            manager.add_tools('formulae', ['gopls', 'k9s'])
            manager.purge_tools()
        self.assertNotIn('Install formulae: gopls', output.getvalue())
        self.assertIn('Install formulae: k9s', output.getvalue())
        self.assertEqual(manager.state['tools']['formulae'], [])
        self.assertEqual(manager.state['tools']['pending'], [])
        self.assertEqual(self.fake.formulae, set())
        self.assertFalse(any(call[0][1] in ('install', 'uninstall') for call in self.fake.calls))
        self.assertFalse(manager.directory.exists())
        self.assertTrue(external.is_file())
        self.assertEqual(before, sorted(str(path.relative_to(self.home)) for path in self.home.rglob('*')))


if __name__ == '__main__':
    unittest.main()
