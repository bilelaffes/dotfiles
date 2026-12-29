"""End-to-end choices in isolated accounts, including a real config-only installation."""
import contextlib
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

with mock.patch.object(sys, 'path', [str(Path(__file__).parents[1] / 'scripts'), *sys.path]):
    import clean


class CleanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.repo = self.base / 'Documents/dotfiles'
        self.repo.mkdir(parents=True)
        (self.repo / 'clean.sh').write_text('fixture')
        self.project = self.base / 'Documents/project'
        self.project.mkdir()
        (self.project / '.git').mkdir()
        (self.project / '.git/config').write_text('local only')
        self.history = self.base / '.bash_history'
        self.history.write_text('fixture')
        self.desktop = self.base / 'Desktop'
        self.desktop.mkdir()
        (self.desktop / 'keep').write_text('keep')
        self.output = io.StringIO()
        redirect = contextlib.ExitStack()
        self.addCleanup(redirect.close)
        redirect.enter_context(contextlib.redirect_stdout(self.output))
        redirect.enter_context(contextlib.redirect_stderr(self.output))

    def install(self):
        (self.base / '.bashrc').write_text('old shell')
        (self.repo / 'shell').mkdir()
        (self.repo / 'shell/bashrc').write_text('installed shell')
        manager = clean.manage.Manager(self.repo, self.base)
        with manager.locked():
            manager.link('shell/bashrc', '.bashrc')

    def invoke(self, targets, *answers, dry_run=False, **options):
        replies = iter(answers)

        def reply(prompt):
            if 'Numéros à retirer' in prompt:
                listing = self.output.getvalue()
                indices = []
                for target in targets:
                    match = re.search(r'^\s*(\d+)\s+' + re.escape(target) + r'(?=\s|$)', listing, re.M)
                    self.assertIsNotNone(match, listing)
                    indices.append(match[1])
                return ','.join(indices)
            return next(replies)

        with mock.patch('builtins.input', side_effect=reply):
            return clean.run(self.base, self.repo, dry_run, interactive=True, **options)

    def test_scoped_cleanup_skips_personal_inventory_and_preserves_or_purges_tools(self):
        self.install()
        with mock.patch.object(clean.offboard, 'inventory', side_effect=AssertionError), \
                mock.patch.object(clean.clean_tree, 'discover', side_effect=AssertionError), \
                mock.patch.object(clean.manage.Manager, 'purge_tools', autospec=True) as purge:
            self.assertEqual(self.invoke([], 'SUPPRIMER', configs_only=True), 0)
            self.assertEqual((self.base / '.bashrc').read_text(), 'old shell')
            purge.assert_not_called()
            self.assertEqual(self.invoke([], 'SUPPRIMER', purge_tools=True), 0)
            self.assertEqual([call.args[0].dry_run for call in purge.call_args_list], [True, False])
        self.assertTrue(self.history.is_file())
        self.assertTrue(self.project.is_dir())

    def test_menu_purge_requires_explicit_choice_and_confirmation(self):
        self.install()
        with mock.patch.object(clean.manage.Manager, 'purge_tools', autospec=True) as purge:
            self.assertEqual(self.invoke(['Restaurer'], ''), 0)
            self.assertTrue((self.base / '.bashrc').is_symlink())
            self.assertEqual([call.args[0].dry_run for call in purge.call_args_list], [True])
            self.assertEqual(self.invoke(['Restaurer'], 'SUPPRIMER'), 0)
            self.assertEqual([call.args[0].dry_run for call in purge.call_args_list], [True, True, False])
            self.assertEqual((self.base / '.bashrc').read_text(), 'old shell')
        self.assertTrue(self.history.is_file())

    def test_menu_restore_only_and_conflicting_choices_do_not_purge(self):
        self.install()
        with mock.patch.object(clean.manage.Manager, 'purge_tools', side_effect=AssertionError):
            self.assertNotEqual(self.invoke(['Désinstaller', 'Restaurer']), 0)
            self.assertTrue((self.base / '.bashrc').is_symlink())
            self.assertEqual(self.invoke(['Désinstaller'], 'SUPPRIMER'), 0)
        self.assertEqual((self.base / '.bashrc').read_text(), 'old shell')

    def test_cli_rejects_mixed_scopes_and_alternate_home_for_file_or_tool_removal(self):
        script = Path(__file__).parents[1] / 'clean.sh'
        for options in (['--configs-only', '--purge-tools'], ['--files-only', '--purge-tools'],
                        ['--target-home', str(self.base)], ['--files-only', '--target-home', str(self.base)],
                        ['--purge-tools', '--target-home', str(self.base)]):
            with self.subTest(options=options):
                result = subprocess.run([script, '--dry-run', *options], capture_output=True)
                self.assertEqual(result.returncode, 2)
        self.assertTrue(self.history.is_file())

    def test_preview_and_cancel_leave_installation_and_files_intact(self):
        self.install()
        for dry_run in [True, False]:
            self.assertEqual(self.invoke(['~/Documents/', '~/.bash_history', 'Désinstaller'],
                                         'TOUT', 'non', dry_run=dry_run), 0)
            self.assertTrue((self.base / '.bashrc').is_symlink())
            self.assertTrue(self.project.is_dir())
            self.assertTrue(self.history.is_file())
            self.assertIn('~/Documents/project', self.output.getvalue())

    def test_folder_all_excludes_clone_and_other_folders(self):
        self.assertEqual(self.invoke(['~/Documents/'], 'TOUT', 'SUPPRIMER'), 0)
        self.assertTrue(self.repo.is_dir())
        self.assertFalse(self.project.exists())
        self.assertTrue(self.history.exists())
        self.assertTrue((self.desktop / 'keep').exists())

    def test_choose_one_item_within_folder(self):
        (self.desktop / 'delete').touch()
        self.assertEqual(self.invoke(['~/Desktop/'], '1', 'SUPPRIMER'), 0)
        self.assertFalse((self.desktop / 'delete').exists())
        self.assertTrue((self.desktop / 'keep').is_file())

    def test_clone_requires_uninstall_when_tracked(self):
        self.install()
        with self.assertRaises(RuntimeError):
            self.invoke(['~/Documents/dotfiles'], 'SUPPRIMER')
        self.assertTrue((self.base / '.bashrc').is_symlink())
        self.assertTrue(self.repo.is_dir())

    def test_combined_cleanup_restores_then_removes_clone_last(self):
        self.install()
        targets = ['~/Documents/dotfiles', '~/.bash_history', '~/Documents/', 'Désinstaller']
        self.assertEqual(self.invoke(targets, 'TOUT', 'SUPPRIMER'), 0)
        self.assertEqual((self.base / '.bashrc').read_text(), 'old shell')
        self.assertTrue((self.base / '.local/state/dotfiles/state.json').is_file())
        self.assertFalse(self.history.exists())
        self.assertEqual(list((self.base / 'Documents').iterdir()), [])
        output = self.output.getvalue()
        self.assertGreater(output.index('Supprimé  ~/Documents/dotfiles'),
                           output.index('Supprimé  ~/Documents/project'))

    def test_uninstall_conflict_preserves_all_selected_data(self):
        self.install()
        (self.base / '.bashrc').unlink()
        (self.base / '.bashrc').write_text('new shell')
        with self.assertRaises(RuntimeError):
            self.invoke(['~/Documents/', '~/.bash_history', 'Désinstaller'], 'TOUT', 'SUPPRIMER')
        self.assertTrue(self.project.is_dir())
        self.assertTrue(self.history.is_file())
        self.assertEqual((self.base / '.bashrc').read_text(), 'new shell')

    def test_no_terminal_gives_inventory_only_or_refuses(self):
        with mock.patch('builtins.input', side_effect=AssertionError):
            self.assertEqual(clean.run(self.base, self.repo, dry_run=True, interactive=False), 0)
            self.assertIn('~/Documents/project', self.output.getvalue())
            self.assertNotEqual(clean.run(self.base, self.repo, dry_run=False, interactive=False), 0)
        self.assertTrue(self.project.is_dir())
