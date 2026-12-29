import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    'clean_tree_under_test', Path(__file__).parents[1] / 'scripts/clean_tree.py')
clean_tree = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = clean_tree
SPEC.loader.exec_module(clean_tree)


class CleanTreeTests(unittest.TestCase):
    def setUp(self):
        output = contextlib.ExitStack()
        self.addCleanup(output.close)
        output.enter_context(contextlib.redirect_stdout(io.StringIO()))
        output.enter_context(contextlib.redirect_stderr(io.StringIO()))
        temporary = tempfile.TemporaryDirectory(prefix='test-clean-tree-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = self.root / 'account'
        self.base.mkdir()
        self.repo = self.base / 'Projects/active-dotfiles'
        self.repo.mkdir(parents=True)
        self.outside = self.root / 'outside'
        self.outside.mkdir()

    def file(self, relative, text='keep'):
        path = self.base / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def entries(self, repo=None):
        result = clean_tree.discover(self.base, repo or self.repo)
        for entry in result:
            self.assertIsInstance(entry.path, Path)
            self.assertFalse(entry.path.is_absolute())
        return {entry.path: entry for entry in result}

    def plan(self, *relative_paths):
        entries = self.entries()
        return clean_tree.plan(self.base, [entries[Path(p)] for p in relative_paths])

    def assert_refused(self, plan):
        try:
            result = clean_tree.apply(self.base, plan)
        except (OSError, RuntimeError):
            return
        self.assertFalse(result)

    def test_selective_cleanup_preserves_roots_neighbors_and_unrecognized_folders(self):
        self.file('Documents/project/.git/config', 'fixture git data')
        self.file('Documents/project/.hidden', 'hidden data')
        self.file('Documents/.hidden-file', 'hidden root child')
        self.file('Documents/.git/config', 'hidden direct directory')
        self.file('Projects/example/main.py', 'example')
        keep = [self.file(p) for p in ('Documents/neighbor.txt', 'Downloads/keep',
                'Desktop/keep', 'Projects/neighbor/keep', '.config/keep', 'Unlisted/keep')]
        entries = self.entries()
        self.assertIn(Path('Documents/.hidden-file'), entries)
        self.assertIn(Path('Documents/.git'), entries)
        self.assertIn(Path('Projects/example'), entries)
        self.assertNotIn(Path('Documents/project/.git'), entries)
        self.assertNotIn(Path('.config/keep'), entries)
        self.assertNotIn(Path('Unlisted/keep'), entries)
        selected = ('Documents/project', 'Documents/.hidden-file', 'Documents/.git', 'Projects/example')
        self.assertTrue(clean_tree.apply(self.base, self.plan(*selected)))
        for relative in selected:
            self.assertFalse((self.base / relative).exists())
        for relative in ('Documents', 'Downloads', 'Desktop', 'Projects'):
            self.assertTrue((self.base / relative).is_dir())
        for path in keep:
            self.assertEqual(path.read_text(), 'keep')
        self.assertTrue(self.repo.is_dir())

    def test_media_and_public_folders_support_french_and_english(self):
        names = ('Pictures', 'Images', 'Music', 'Musique', 'Videos', 'Movies', 'Vide\u0301os', 'Public')
        files = [self.file(name + '/.hidden/test') for name in names]
        entries = self.entries()
        selected = [item for item in entries.values() if item.path.name == '.hidden']
        self.assertEqual(len(selected), len(names))
        self.assertTrue(clean_tree.apply(self.base, clean_tree.plan(self.base, selected)))
        for path in files:
            self.assertFalse(path.exists())
            self.assertTrue(path.parent.parent.is_dir())

    def test_active_repository_and_its_containing_child_are_marked(self):
        self.assertTrue(self.entries()[Path('Projects/active-dotfiles')].contains_repo)
        nested_repo = self.base / 'Documents/work/dotfiles'
        nested_repo.mkdir(parents=True)
        entries = self.entries(repo=nested_repo)
        self.assertTrue(entries[Path('Documents/work')].contains_repo)
        self.assertFalse(entries[Path('Projects/active-dotfiles')].contains_repo)

    def test_planning_does_not_delete_and_replaced_file_is_preserved(self):
        path = self.file('Downloads/item', 'original')
        plan = self.plan('Downloads/item')
        self.assertEqual(path.read_text(), 'original')
        saved = self.root / 'saved-original'
        path.rename(saved)
        path.write_text('replacement')
        self.assert_refused(plan)
        self.assertEqual(path.read_text(), 'replacement')
        self.assertEqual(saved.read_text(), 'original')

    def test_file_edited_after_planning_is_preserved(self):
        path = self.file('Desktop/item', 'original')
        plan = self.plan('Desktop/item')
        path.write_text('new content with a different size')
        self.assert_refused(plan)
        self.assertEqual(path.read_text(), 'new content with a different size')

    def test_discovery_does_not_follow_symlinked_root(self):
        (self.outside / 'keep').write_text('external')
        link = self.base / 'Downloads'
        link.symlink_to(self.outside, target_is_directory=True)
        self.assertFalse(any(p.parts[0] == 'Downloads' for p in self.entries()))
        self.assertTrue(link.is_symlink())
        self.assertEqual((self.outside / 'keep').read_text(), 'external')

    def test_selected_links_are_unlinked_without_following_external_targets(self):
        external = self.outside / 'keep'
        external.write_text('external')
        self.file('Documents/project/.git/config')
        direct = self.base / 'Documents/link'
        direct.symlink_to(external)
        (self.base / 'Documents/project/external').symlink_to(self.outside, target_is_directory=True)
        self.assertTrue(clean_tree.apply(self.base, self.plan('Documents/link', 'Documents/project')))
        self.assertFalse(direct.is_symlink())
        self.assertFalse((self.base / 'Documents/project').exists())
        self.assertEqual(external.read_text(), 'external')

    def test_root_replaced_by_symlink_after_planning_is_not_followed(self):
        self.file('Downloads/item', 'original')
        plan = self.plan('Downloads/item')
        saved = self.root / 'original-downloads'
        (self.base / 'Downloads').rename(saved)
        (self.outside / 'item').write_text('external')
        (self.base / 'Downloads').symlink_to(self.outside, target_is_directory=True)
        self.assert_refused(plan)
        self.assertEqual((self.outside / 'item').read_text(), 'external')
        self.assertEqual((saved / 'item').read_text(), 'original')

    def test_new_unplanned_file_is_never_deleted(self):
        self.file('Desktop/folder/initial')
        planned = self.plan('Desktop/folder')
        added = self.file('Desktop/folder/added')
        self.assert_refused(planned)
        self.assertEqual(added.read_text(), 'keep')

    def test_nested_mount_is_refused_before_any_removal(self):
        external = self.file('Documents/project/mount/keep')
        member = self.entries()[Path('Documents/project')]
        mount = external.parent.stat().st_ino
        with mock.patch.object(clean_tree, 'volume',
                               side_effect=lambda fd: int(clean_tree.os.fstat(fd).st_ino == mount)):
            with self.assertRaises(RuntimeError):
                clean_tree.plan(self.base, [member])
        self.assertEqual(external.read_text(), 'keep')
