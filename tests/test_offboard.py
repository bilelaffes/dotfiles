"""Exercise the unified cleanup's files-only selection workflow."""

import contextlib
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock


with mock.patch.object(sys, 'path', [str(Path(__file__).parents[1] / 'scripts'), *sys.path]):
    import clean


class OffboardWorkflowTests(unittest.TestCase):
    SELECTABLE = ('.bash_history', '.config/gh/hosts.yml', '.aws/credentials')
    PRESERVED = (
        '.bashrc', '.bash_profile', '.aws/config', '.aws/notes.txt',
        '.config/gh/config.yml', '.config/gh/notes.txt',
        '.local/state/dotfiles/state.json',
        '.local/state/dotfiles/backups/original-shell',
        'Documents/notes.txt', 'Downloads/archive.txt', 'Desktop/draft.txt',
        'projects/example/main.py', 'projects/example/.git/config',
    )
    SECRET = 'SYNTHETIC_OFFBOARD_CONTENT_MUST_NOT_BE_PRINTED'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='test-offboard-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = self.root / 'fixture-account'
        self.base.mkdir()
        self.repo = self.root / 'fixture-repo'
        self.repo.mkdir()
        self.outside = self.root / 'outside-account'
        self.outside.mkdir()

    def make_file(self, relative, content=None):
        path = self.base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if content is not None else self.SECRET + '\n')
        return path

    def make_candidates(self):
        return {relative: self.make_file(relative) for relative in self.SELECTABLE}

    def make_neighbors(self):
        return {relative: self.make_file(relative, 'KEEP ' + relative + '\n')
                for relative in self.PRESERVED}

    def assert_neighbors_unchanged(self, paths):
        for relative, path in paths.items():
            self.assertTrue(path.is_file(), relative)
            self.assertEqual(path.read_text(), 'KEEP ' + relative + '\n')

    @staticmethod
    def listed_paths(output):
        # Match the documented display, not implementation-specific objects.
        return {match.group(2): int(match.group(1))
                for match in re.finditer(r'^\s*(\d+)\s+(~/\S+)(?=\s|$)',
                                         output, re.MULTILINE)}

    def invoke(self, selection=None, confirmation='SUPPRIMER', dry_run=False,
               interactive=True, before_confirmation=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        questions = []

        def answer(prompt=''):
            questions.append(prompt)
            if len(questions) == 1:
                displayed = self.listed_paths(stdout.getvalue())
                if callable(selection):
                    return selection(displayed)
                if isinstance(selection, (list, tuple)):
                    for relative in selection:
                        self.assertIn('~/' + relative, displayed)
                    return ' '.join(str(displayed['~/' + relative]) for relative in selection)
                return '' if selection is None else selection
            if len(questions) == 2:
                self.assertFalse(dry_run, 'A preview must not request deletion confirmation')
                if before_confirmation:
                    before_confirmation()
                return confirmation
            self.fail('Unexpected additional question')

        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with mock.patch('builtins.input', side_effect=answer) as input_mock:
                result = clean.run(self.base, self.repo, dry_run=dry_run,
                                   interactive=interactive, files_only=True)
        # A mocked input() does not print its prompt; include it in disclosure checks.
        output = stdout.getvalue() + stderr.getvalue() + '\n'.join(str(p) for p in questions)
        return result, output, input_mock.call_count

    def test_selecting_each_sensitive_file_preserves_unselected_files_and_neighbors(self):
        neighbors = self.make_neighbors()
        for selected in self.SELECTABLE:
            with self.subTest(selected=selected):
                candidates = self.make_candidates()
                result, output, questions = self.invoke(selection=[selected])
                self.assertEqual(result, 0, output)
                self.assertEqual(questions, 2)
                self.assertFalse(candidates[selected].exists())
                for relative, path in candidates.items():
                    if relative != selected:
                        self.assertEqual(path.read_text(), self.SECRET + '\n')
                self.assert_neighbors_unchanged(neighbors)
                self.assertNotIn(self.SECRET, output)

    def test_comma_and_range_selection_deletes_only_displayed_choices(self):
        candidates = self.make_candidates()
        keep = self.make_file('Documents/keep.txt', 'KEEP')

        def select(displayed):
            indices = sorted(displayed['~/' + relative] for relative in self.SELECTABLE)
            self.assertEqual(indices, list(range(indices[0], indices[0] + 3)))
            return '{}, {}-{}'.format(indices[0], indices[1], indices[2])

        result, output, questions = self.invoke(selection=select)
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 2)
        self.assertTrue(all(not path.exists() for path in candidates.values()))
        self.assertEqual(keep.read_text(), 'KEEP')

    def test_noninteractive_preview_lists_without_questions_or_changes(self):
        candidates, neighbors = self.make_candidates(), self.make_neighbors()
        result, output, questions = self.invoke(dry_run=True, interactive=False)
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 0)
        displayed = self.listed_paths(output)
        for relative, path in candidates.items():
            self.assertIn('~/' + relative, displayed)
            self.assertEqual(path.read_text(), self.SECRET + '\n')
        self.assert_neighbors_unchanged(neighbors)
        self.assertNotIn(self.SECRET, output)

    def test_interactive_preview_selects_without_confirmation_or_changes(self):
        candidates = self.make_candidates()
        result, output, questions = self.invoke(selection=list(self.SELECTABLE), dry_run=True)
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 1)
        for path in candidates.values():
            self.assertEqual(path.read_text(), self.SECRET + '\n')
        self.assertNotIn(self.SECRET, output)

    def test_files_only_never_inventories_folders_or_tools(self):
        neighbors = self.make_neighbors()
        with mock.patch.object(clean.clean_tree, 'discover',
                               side_effect=AssertionError('Folder inventory must not run')) as discover:
            with mock.patch.object(clean, 'uninstall',
                                   side_effect=AssertionError('Tool inventory must not run')) as uninstall:
                for dry_run in (True, False):
                    with self.subTest(dry_run=dry_run):
                        candidates = self.make_candidates()
                        result, output, _ = self.invoke(selection=list(self.SELECTABLE), dry_run=dry_run)
                        self.assertEqual(result, 0, output)
                        self.assertEqual([path.exists() for path in candidates.values()],
                                         [dry_run] * len(candidates))
                        self.assert_neighbors_unchanged(neighbors)
                discover.assert_not_called()
                uninstall.assert_not_called()

    def test_noninteractive_deletion_is_refused_without_questions(self):
        candidates = self.make_candidates()
        result, output, questions = self.invoke(interactive=False)
        self.assertNotEqual(result, 0, output)
        self.assertEqual(questions, 0)
        self.assertTrue(all(path.exists() for path in candidates.values()))

    def test_empty_selection_cancels_without_confirmation(self):
        candidates = self.make_candidates()
        result, output, questions = self.invoke(selection='')
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 1)
        self.assertTrue(all(path.exists() for path in candidates.values()))

    def test_confirmation_must_match_the_required_word(self):
        for confirmation in ('', 'NON', 'supprimer'):
            with self.subTest(confirmation=confirmation):
                candidates = self.make_candidates()
                result, output, questions = self.invoke(
                    selection=list(self.SELECTABLE), confirmation=confirmation)
                self.assertEqual(result, 0, output)
                self.assertEqual(questions, 2)
                self.assertTrue(all(path.exists() for path in candidates.values()))

    def test_invalid_selection_cannot_target_unlisted_files(self):
        candidates, neighbors = self.make_candidates(), self.make_neighbors()
        for selection in ('999999', '0', '-1', '../Documents/notes.txt',
                          '~/.bashrc', '1; rm -rf Documents', '4-2'):
            with self.subTest(selection=selection):
                result, output, questions = self.invoke(selection=selection)
                self.assertNotEqual(result, 0, output)
                self.assertLessEqual(questions, 1)
                self.assertTrue(all(path.exists() for path in candidates.values()))
                self.assert_neighbors_unchanged(neighbors)

    def test_empty_account_needs_no_questions(self):
        result, output, questions = self.invoke()
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 0)

    def test_only_recognized_aws_cache_files_are_offered_individually(self):
        basename = 'a' * 40 + '.json'
        cli = self.make_file('.aws/cli/cache/' + basename)
        sso = self.make_file('.aws/sso/cache/' + basename)
        notes = self.make_file('.aws/cli/cache/notes.json')
        nested = self.make_file('.aws/cli/cache/archive/' + basename)
        result, output, _ = self.invoke(selection=['.aws/cli/cache/' + basename])
        self.assertEqual(result, 0, output)
        self.assertFalse(cli.exists())
        self.assertIn('~/.aws/sso/cache/' + basename, self.listed_paths(output))
        for kept in (sso, notes, nested):
            self.assertTrue(kept.is_file())
        self.assertNotIn('notes.json', output)
        self.assertNotIn('archive/', output)

    def test_hard_links_directories_and_pipes_are_excluded(self):
        document = self.make_file('Documents/keep.txt')
        os.link(document, self.base / '.bash_history')
        folder = self.make_file('.aws/credentials/important')
        os.mkfifo(self.base / '.zsh_history')
        result, output, questions = self.invoke()
        self.assertEqual(result, 0, output)
        self.assertEqual(questions, 0)
        self.assertEqual(self.listed_paths(output), {})
        self.assertTrue((self.base / '.bash_history').samefile(document))
        self.assertTrue(folder.is_file())
        self.assertTrue((self.base / '.zsh_history').is_fifo())

    def test_interruption_during_confirmation_leaves_selection_untouched(self):
        original = self.make_file('.ssh/id_ed25519')
        for error in (EOFError, KeyboardInterrupt):
            with self.subTest(error=error):
                result, output, _ = self.invoke(
                    selection=['.ssh/id_ed25519'], before_confirmation=mock.Mock(side_effect=error))
                self.assertEqual(result, 0, output)
                self.assertEqual(original.read_text(), self.SECRET + '\n')

    def test_leaf_symlink_and_its_external_target_are_preserved(self):
        external = self.outside / 'external-history'
        external.write_text(self.SECRET)
        link = self.base / '.bash_history'
        link.symlink_to(external)

        def select_if_offered(displayed):
            return str(displayed['~/.bash_history']) if '~/.bash_history' in displayed else ''

        result, output, questions = self.invoke(selection=select_if_offered)
        if questions and '~/.bash_history' in self.listed_paths(output):
            self.assertNotEqual(result, 0, output)
        self.assertTrue(link.is_symlink())
        self.assertEqual(external.read_text(), self.SECRET)
        self.assertNotIn(self.SECRET, output)

    def test_parent_symlink_is_not_traversed_or_removed(self):
        external = self.outside / 'credentials'
        external.write_text(self.SECRET)
        parent = self.base / '.aws'
        parent.symlink_to(self.outside, target_is_directory=True)

        def select_if_offered(displayed):
            return str(displayed['~/.aws/credentials']) if '~/.aws/credentials' in displayed else ''

        result, output, questions = self.invoke(selection=select_if_offered)
        if questions and '~/.aws/credentials' in self.listed_paths(output):
            self.assertNotEqual(result, 0, output)
        self.assertTrue(parent.is_symlink())
        self.assertEqual(external.read_text(), self.SECRET)
        self.assertNotIn(self.SECRET, output)

    def test_file_replaced_while_confirming_is_not_deleted(self):
        path = self.make_file('.bash_history')
        original = self.base / 'saved-original-history'

        def replace_file():
            path.rename(original)
            path.write_text('REPLACEMENT MUST SURVIVE')

        result, output, _ = self.invoke(selection=['.bash_history'],
                                        before_confirmation=replace_file)
        self.assertNotEqual(result, 0, output)
        self.assertEqual(path.read_text(), 'REPLACEMENT MUST SURVIVE')
        self.assertEqual(original.read_text(), self.SECRET + '\n')

    def test_leaf_changed_to_symlink_while_confirming_is_preserved(self):
        path = self.make_file('.bash_history')
        external = self.outside / 'important-file'
        external.write_text('OUTSIDE MUST SURVIVE')

        def replace_with_symlink():
            path.unlink()
            path.symlink_to(external)

        result, output, _ = self.invoke(selection=['.bash_history'],
                                        before_confirmation=replace_with_symlink)
        self.assertNotEqual(result, 0, output)
        self.assertTrue(path.is_symlink())
        self.assertEqual(external.read_text(), 'OUTSIDE MUST SURVIVE')

    def test_parent_changed_to_symlink_while_confirming_is_preserved(self):
        self.make_file('.aws/credentials')
        external = self.outside / 'credentials'
        external.write_text('OUTSIDE MUST SURVIVE')
        parent = self.base / '.aws'
        original = self.base / 'saved-original-aws'

        def replace_parent():
            parent.rename(original)
            parent.symlink_to(self.outside, target_is_directory=True)

        result, output, _ = self.invoke(selection=['.aws/credentials'],
                                        before_confirmation=replace_parent)
        self.assertNotEqual(result, 0, output)
        self.assertTrue(parent.is_symlink())
        self.assertEqual(external.read_text(), 'OUTSIDE MUST SURVIVE')
        self.assertEqual((original / 'credentials').read_text(), self.SECRET + '\n')
