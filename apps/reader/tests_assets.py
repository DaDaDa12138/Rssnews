"""Guard the django-pipeline manifest against renamed or duplicated vendor files.

A stale entry in newsblur_web/assets.yml fails quietly: django-pipeline skips the
file, the bundle still builds, and the page loads without jQuery until some
inline script throws. These tests turn that into a test failure instead.
"""

import glob
import os

import yaml
from django.conf import settings
from django.test import SimpleTestCase

ASSETS_FILE = os.path.join(settings.BASE_DIR, "newsblur_web", "assets.yml")
# assets.yml entries are relative to the repository media tree, not MEDIA_ROOT:
# the isolated test profile redirects uploads to a scratch directory.
MEDIA_ROOT = os.path.join(settings.NEWSBLUR_DIR, "media")


class AssetManifestTests(SimpleTestCase):
    def setUp(self):
        with open(ASSETS_FILE, encoding="utf-8") as fh:
            self.manifest = yaml.safe_load(fh)

    def test_every_javascript_entry_matches_a_file(self):
        for bundle, entries in self.manifest["javascripts"].items():
            for entry in entries:
                # js/build/ is produced by utils/build_modules.py in the image build;
                # CI checks source entries, not the generated bundle.
                if entry.startswith("js/build/"):
                    continue
                matches = glob.glob(os.path.join(MEDIA_ROOT, entry))
                self.assertTrue(
                    matches,
                    "%s: js/%s matches no file under %s" % (bundle, entry, MEDIA_ROOT),
                )

    def test_vendored_jquery_and_underscore_are_the_expected_versions(self):
        jquery_path = os.path.join(MEDIA_ROOT, "js", "vendor", "jquery-3.7.1.min.js")
        underscore_path = os.path.join(MEDIA_ROOT, "js", "vendor", "underscore-1.13.7.js")
        with open(jquery_path, encoding="utf-8") as fh:
            self.assertIn("jQuery v3.7.1", fh.read(200))
        with open(underscore_path, encoding="utf-8") as fh:
            self.assertIn("1.13.7", fh.read())

    def test_tsort_plugin_ships_with_the_reader_bundle(self):
        """reader.js sorts feeds with $.fn.tsort, which only exists in the vendor file.

        Without it every caller dies with "tsort is not a function"; the Site
        settings modal builds its folder chooser through that path, so the whole
        sidebar context menu looked dead while the bundle still loaded fine.
        """
        vendor = self.manifest["javascripts"]["common_vendor"]
        self.assertIn("js/vendor/jquery.tinysort.js", vendor)

        plugin = os.path.join(MEDIA_ROOT, "js", "vendor", "jquery.tinysort.js")
        self.assertTrue(os.path.exists(plugin), plugin)
        with open(plugin, encoding="utf-8") as fh:
            self.assertIn("$.fn.tsort", fh.read())

        callers = []
        for path in glob.glob(os.path.join(MEDIA_ROOT, "js", "newsblur", "**", "*.js"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                if ".tsort(" in fh.read():
                    callers.append(path)
        self.assertTrue(callers, "no .tsort() caller left; the vendor file can go")

    def test_underscore_glob_matches_exactly_one_file(self):
        # js/vendor/underscore-*.js is a glob: leaving the previous release next
        # to the new one loads both and silently keeps whichever runs last.
        matches = glob.glob(os.path.join(MEDIA_ROOT, "js", "vendor", "underscore-*.js"))
        self.assertEqual(len(matches), 1, matches)
