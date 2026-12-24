import shutil
import subprocess

import cv2
import numpy as np
import pytest

from roomscan import viewer


def cloud(n=1000, seed=0):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(n, 3))
    xyz = 200 * v / np.linalg.norm(v, axis=1, keepdims=True)
    return xyz, rng.integers(60, 255, (n, 3)).astype(np.uint8)


PATH = np.array([[np.cos(a) * 50, np.sin(a) * 50, 0.0] for a in np.linspace(0, 6.28, 30)])


def test_viewer_is_self_contained(tmp_path):
    xyz, rgb = cloud()
    p = tmp_path / "viewer.html"
    viewer.write_viewer(p, xyz, rgb, PATH, {0: np.array([200.0, 0.0, 0.0])}, "cm")
    html = p.read_text()
    assert "<script src" not in html and "http://" not in html and "https://" not in html
    assert "getContext" in html and 'name="viewport"' in html
    assert "1,000 points" in html and "showing" not in html
    assert "units: cm" in html and '"markers": {"0": [200.0, 0.0, 0.0]}' in html


def test_viewer_subsamples_and_says_so(tmp_path):
    xyz, rgb = cloud()
    p = tmp_path / "viewer.html"
    viewer.write_viewer(p, xyz, rgb, PATH, {}, "cm", max_points=100)
    assert "showing 100 of 1,000 points" in p.read_text()


def test_viewer_says_when_units_are_not_real(tmp_path):
    xyz, rgb = cloud(50)
    p = tmp_path / "viewer.html"
    viewer.write_viewer(p, xyz, rgb, PATH, {}, "arbitrary")
    assert "scale unknown" in p.read_text().lower()


BROWSER_CHECK = r"""
const { chromium } = require('playwright');
(async () => {
  const browser = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto('file://' + process.argv[2]);
  await page.waitForTimeout(800);
  await page.screenshot({ path: process.argv[3] });
  await browser.close();
  if (errors.length) { console.log('ERRORS ' + errors.join(' | ')); process.exit(1); }
  console.log('OK');
})().catch(e => { console.log('LAUNCH ' + e); process.exit(2); });
"""


def test_viewer_runs_in_a_real_browser(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    xyz, rgb = cloud(5000)
    page, shot, script = tmp_path / "viewer.html", tmp_path / "shot.png", tmp_path / "check.js"
    viewer.write_viewer(page, xyz, rgb, PATH, {0: np.array([200.0, 0.0, 0.0])}, "cm")
    script.write_text(BROWSER_CHECK)
    run = subprocess.run(["node", str(script), str(page), str(shot)], capture_output=True, text=True, timeout=120)
    if run.returncode == 2 or "Cannot find module" in run.stderr:
        pytest.skip("playwright is not available: " + (run.stdout + run.stderr)[-200:])
    assert run.returncode == 0 and "OK" in run.stdout, run.stdout + run.stderr
    img = cv2.imread(str(shot))
    background = img[5, 5].astype(int)
    different = (np.abs(img.astype(int) - background).sum(axis=2) > 60).mean()
    assert different > 0.01, "the canvas looks blank"
    # on a portrait phone the whole cloud must fit: nothing drawn at the left and right edges
    busy = np.abs(img.astype(int) - background).sum(axis=2) > 60
    edge = max(2, img.shape[1] // 50)
    middle = busy[img.shape[0] // 4 : 3 * img.shape[0] // 4]
    assert middle[:, :edge].mean() < 0.005 and middle[:, -edge:].mean() < 0.005, "the cloud is clipped at the sides"
