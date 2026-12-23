"""Content-based placement of mosaic photos (image_alignment)."""
import math
import unittest

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

from image_alignment import align_by_content, needs_content_alignment

GROUND_M = 400.0          # square scene, metres
GROUND_PX = 1600          # scene texture resolution (0.25 m/px)
PHOTO_W_M, PHOTO_H_M = 150.0, 112.5
PHOTO_W_PX, PHOTO_H_PX = 320, 240


def _scene(seed=0):
    rng = np.random.default_rng(seed)
    img = np.zeros((GROUND_PX, GROUND_PX), np.float32)
    for size in (3, 9, 27):
        noise = rng.random((GROUND_PX // size + 1, GROUND_PX // size + 1)).astype(np.float32)
        img += cv2.resize(noise, (GROUND_PX, GROUND_PX), interpolation=cv2.INTER_CUBIC)[:GROUND_PX, :GROUND_PX]
    img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)


def _true_h(cx, cy, theta_deg):
    """Normalized photo coords -> scene metres (x east, y south)."""
    t = math.radians(theta_deg)
    R = np.array([[math.cos(t), -math.sin(t)], [math.sin(t), math.cos(t)]])
    A = R @ np.diag([PHOTO_W_M, PHOTO_H_M])
    H = np.eye(3)
    H[:2, :2] = A
    H[:2, 2] = np.array([cx, cy]) - A @ np.array([0.5, 0.5])
    return H


def _photo(scene, H_m):
    """Render what a camera placed at H_m sees."""
    px_per_m = GROUND_PX / GROUND_M
    S = np.diag([1 / (PHOTO_W_PX - 1), 1 / (PHOTO_H_PX - 1), 1.0])     # photo px -> normalized
    G = np.diag([px_per_m, px_per_m, 1.0])                              # metres -> scene px
    M = G @ H_m @ S
    return cv2.warpPerspective(scene, M, (PHOTO_W_PX, PHOTO_H_PX), flags=cv2.WARP_INVERSE_MAP)


def _apply(H, pts):
    p = np.c_[pts, np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3]


CORNERS = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)


@unittest.skipIf(cv2 is None, "opencv not installed")
class TestAlignByContent(unittest.TestCase):
    def _survey(self, rotations):
        """3x3 grid of overlapping photos; GPS placement knows positions but not rotation."""
        scene = _scene()
        T_inv = np.diag([1 / GROUND_M, 1 / GROUND_M, 1.0])
        images, truth, h_gps = [], [], []
        for k, (cx, cy) in enumerate([(x, y) for y in (130, 200, 270) for x in (130, 200, 270)]):
            H = _true_h(cx, cy, rotations[k])
            images.append(_photo(scene, H))
            truth.append(H)
            h_gps.append(T_inv @ _true_h(cx, cy, 0.0))
        return images, truth, h_gps

    def test_recovers_unknown_camera_rotation(self):
        rotations = [25, -20, 15, -30, 10, 20, -15, 30, -25]
        images, truth, h_gps = self._survey(rotations)
        aligned, metrics = align_by_content(images, h_gps, (GROUND_M, GROUND_M))
        self.assertTrue(metrics["applied"], metrics)
        T = np.diag([GROUND_M, GROUND_M, 1.0])
        before = max(np.abs(_apply(T @ g, CORNERS) - _apply(t, CORNERS)).max() for g, t in zip(h_gps, truth))
        after = max(np.abs(_apply(T @ a, CORNERS) - _apply(t, CORNERS)).max() for a, t in zip(aligned, truth))
        self.assertGreater(before, 20.0)
        self.assertLess(after, 3.0, f"corner error {after:.2f} m (GPS-only {before:.2f} m)")
        self.assertLess(metrics["seam_error_aligned_m"], metrics["seam_error_gps_m"])

    def test_does_not_shrink_the_mosaic(self):
        images, truth, h_gps = self._survey([0] * 9)
        aligned, _metrics = align_by_content(images, h_gps, (GROUND_M, GROUND_M))
        T = np.diag([GROUND_M, GROUND_M, 1.0])
        for a in aligned:
            width = np.linalg.norm(_apply(T @ a, np.array([[1.0, 0.5]])) - _apply(T @ a, np.array([[0.0, 0.5]])))
            self.assertAlmostEqual(width, PHOTO_W_M, delta=0.05 * PHOTO_W_M)

    def test_unrelated_photos_keep_gps_placement(self):
        rng = np.random.default_rng(3)
        images = [rng.integers(0, 255, (PHOTO_H_PX, PHOTO_W_PX, 3), dtype=np.uint8) for _ in range(3)]
        T_inv = np.diag([1 / GROUND_M, 1 / GROUND_M, 1.0])
        h_gps = [T_inv @ _true_h(100 + 50 * k, 200, 0.0) for k in range(3)]
        aligned, metrics = align_by_content(images, h_gps, (GROUND_M, GROUND_M))
        self.assertFalse(metrics["applied"])
        for a, g in zip(aligned, h_gps):
            np.testing.assert_array_equal(a, g)

    def test_single_photo_is_unchanged(self):
        h = [np.eye(3)]
        aligned, metrics = align_by_content([np.zeros((10, 10, 3), np.uint8)], h, (100.0, 100.0))
        self.assertIs(aligned, h)
        self.assertFalse(metrics["applied"])


class TestNeedsContentAlignment(unittest.TestCase):
    def test_photos_with_gimbal_yaw_keep_gps_placement(self):
        rows = [{"gimbal_yaw": 10.0}, {"gimbal_yaw": 12.0}, {"gimbal_yaw": None}]
        self.assertFalse(needs_content_alignment(rows))

    def test_photos_without_attitude_are_aligned_by_content(self):
        rows = [{"gimbal_yaw": None}, {"gimbal_yaw": None}, {"gimbal_yaw": 5.0}]
        self.assertTrue(needs_content_alignment(rows))
        self.assertTrue(needs_content_alignment([{}, {}]))

    def test_empty_mission(self):
        self.assertFalse(needs_content_alignment([]))


if __name__ == "__main__":
    unittest.main()
