"""Place mosaic photos by what they show, for photos without camera attitude.

When a photo carries no gimbal angles, its rotation is guessed from the GPS
track and it is assumed to look straight down. On drones without a gimbal
(fixed cameras, fixed wings) that guess is far off: the camera swings tens of
degrees around the track and tilts with the airframe, so neighbouring photos
do not line up.

This module solves every photo's placement from the photos themselves:

1. Match features between photos whose GPS positions are close.
2. Chain the pairwise matches along a spanning tree to get a first placement
   per connected group, then fit that group to the GPS positions (shift,
   rotation, scale).
3. Refine all placements together (least squares): matched points must land on
   the same spot, and each photo's centre stays near its GPS placement.

The result is used only when it is better than the GPS placement; otherwise
the GPS placement is returned unchanged.

Homographies follow the stitcher's convention: normalized image coordinates
([0, 1]^2, x right, y down) to normalized canvas coordinates ([0, 1]^2, north
up). Internally they are solved in canvas metres.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

import progress

MIN_INLIERS = 30
MIN_INLIER_RATIO = 0.25
POINTS_PER_PAIR = 15
# Each photo is matched against at most this many photos nearest by GPS.
NEIGHBOURS = 10
# Where a photo's centre may land relative to its GPS placement (metres, 1 sigma).
# Loose on purpose: a 15 degree tilt at 100 m moves the view ~27 m.
GPS_SIGMA_M = 15.0
MATCH_SIGMA_M = 0.5
# Pairs whose GPS placements are further apart than this many photo diagonals
# are not matched (repetitive ground such as grass gives false matches).
PAIR_RANGE_DIAGONALS = 1.0


def _apply(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = np.c_[pts, np.ones(len(pts))] @ H.T
    return p[:, :2] / p[:, 2:3]


def _norm_pts(pts: np.ndarray, img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    return pts / np.array([max(w - 1, 1), max(h - 1, 1)], dtype=np.float64)


def _features(images, cv2):
    sift = cv2.SIFT_create(2000)
    out = []
    for img in images:
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
        out.append(sift.detectAndCompute(gray, None))
    return out


def _plausible(M: np.ndarray) -> bool:
    """Reject pairwise homographies that fold, flip or change scale a lot."""
    A = M[:2, :2] / M[2, 2]
    det = float(np.linalg.det(A))
    return 0.4 < det < 2.5 and abs(M[2, 0]) < 1.0 and abs(M[2, 1]) < 1.0


def _match_pairs(images, h_m, cv2) -> dict:
    """Pairwise matches for photos whose GPS placements are near each other.

    Returns {(i, j): (ni, nj, M)} with ni, nj matched points in normalized
    image coordinates and M the homography taking nj to ni.
    """
    centres = np.array([_apply(H, np.array([[0.5, 0.5]]))[0] for H in h_m])
    diag = max(
        float(np.linalg.norm(_apply(H, np.array([[0.0, 0.0]])) - _apply(H, np.array([[1.0, 1.0]]))))
        for H in h_m
    )
    reach = PAIR_RANGE_DIAGONALS * diag
    candidates = set()
    for i in range(len(images)):
        dist = np.linalg.norm(centres - centres[i], axis=1)
        for j in np.argsort(dist)[1: NEIGHBOURS + 1]:
            if dist[j] < reach:
                candidates.add((min(i, int(j)), max(i, int(j))))
    candidates = sorted(candidates)
    feats = _features(images, cv2)
    matcher = cv2.FlannBasedMatcher({"algorithm": 1, "trees": 4}, {"checks": 48})
    pairs: dict = {}
    for n, (i, j) in enumerate(candidates):
        if n % 20 == 0:
            progress.report(0.03 + 0.06 * n / max(len(candidates), 1), "Matching photos")
        (ki, di), (kj, dj) = feats[i], feats[j]
        if di is None or dj is None or len(di) < 2 or len(dj) < 2:
            continue
        good = [a for a, b in (m for m in matcher.knnMatch(di, dj, k=2) if len(m) == 2)
                if a.distance < 0.75 * b.distance]
        if len(good) < MIN_INLIERS:
            continue
        pi = np.float64([ki[m.queryIdx].pt for m in good])
        pj = np.float64([kj[m.trainIdx].pt for m in good])
        ni, nj = _norm_pts(pi, images[i]), _norm_pts(pj, images[j])
        # RANSAC threshold of ~3 px, expressed in normalized units.
        thr = 3.0 / max(images[i].shape[1] - 1, 1)
        M, mask = cv2.findHomography(nj, ni, cv2.RANSAC, thr)
        if M is None or mask is None:
            continue
        keep = mask.ravel().astype(bool)
        if keep.sum() < MIN_INLIERS or keep.mean() < MIN_INLIER_RATIO or not _plausible(M):
            continue
        pairs[(i, j)] = (ni[keep], nj[keep], M / M[2, 2])
    return pairs


def _components(n: int, edges) -> list[list[int]]:
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, j in edges:
        parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for k in range(n):
        groups.setdefault(find(k), []).append(k)
    return list(groups.values())


def _similarity(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Least-squares rotation + uniform scale + shift taking src to dst (Umeyama)."""
    ms, md = src.mean(0), dst.mean(0)
    s, d = src - ms, dst - md
    U, S, Vt = np.linalg.svd(d.T @ s / len(src))
    D = np.diag([1.0, np.sign(np.linalg.det(U @ Vt))])
    R = U @ D @ Vt
    var = (s ** 2).sum() / len(src)
    c = float(np.trace(np.diag(S) @ D) / var) if var > 1e-12 else 1.0
    T = np.eye(3)
    T[:2, :2] = c * R
    T[:2, 2] = md - c * R @ ms
    return T


def _initial_placement(comp, pairs, h_m, gps_c) -> dict[int, np.ndarray]:
    """Chain pairwise homographies along a maximum spanning tree, then fit to GPS."""
    weight = {}
    for (i, j), (ni, _nj, _M) in pairs.items():
        if i in comp and j in comp:
            weight[(i, j)] = len(ni)
    root = max(comp, key=lambda k: sum(w for e, w in weight.items() if k in e))
    placed = {root: h_m[root].copy()}
    while len(placed) < len(comp):
        best = None
        for (i, j), w in weight.items():
            if (i in placed) != (j in placed) and (best is None or w > best[0]):
                best = (w, i, j)
        if best is None:
            break
        _w, i, j = best
        M = pairs[(i, j)][2]                       # takes j's points to i's
        if i in placed:
            placed[j] = placed[i] @ M
        else:
            placed[i] = placed[j] @ np.linalg.inv(M)
    ids = sorted(placed)
    if len(ids) >= 2:
        src = np.array([_apply(placed[k], np.array([[0.5, 0.5]]))[0] for k in ids])
        S = _similarity(src, gps_c[ids])
        placed = {k: S @ placed[k] for k in ids}
    return placed


def _residual_stats(Hs: dict, pairs, width_m: dict) -> dict:
    """Median miss of matched points per pair, measured inside photo i.

    A point of photo j is mapped through both placements into photo i; the miss
    is in photo i's width, converted to metres with its GPS-placed width so
    results do not depend on how large the solver made the photos.
    """
    out = {}
    for (i, j), (ni, nj, _M) in pairs.items():
        if i in Hs and j in Hs:
            q = _apply(np.linalg.inv(Hs[i]) @ Hs[j], nj)
            out[(i, j)] = float(np.median(np.linalg.norm(q - ni, axis=1))) * width_m[i]
    return out


def _refine(ids, init, pairs, gps_c):
    from scipy.optimize import least_squares

    pos = {k: n for n, k in enumerate(ids)}
    rng = np.random.default_rng(0)
    ia, ib, pa, pb = [], [], [], []
    for (i, j), (ni, nj, _M) in pairs.items():
        if i in pos and j in pos:
            sel = rng.choice(len(ni), size=min(POINTS_PER_PAIR, len(ni)), replace=False)
            ia += [pos[i]] * len(sel)
            ib += [pos[j]] * len(sel)
            pa.append(ni[sel])
            pb.append(nj[sel])
    n = len(ids)
    ia, ib = np.array(ia), np.array(ib)
    pa = np.c_[np.vstack(pa), np.ones(len(ia))]
    pb = np.c_[np.vstack(pb), np.ones(len(ib))]
    base = np.stack([init[k] for k in ids])
    gps = gps_c[list(ids)]
    centre = np.array([0.5, 0.5, 1.0])

    # Photo width in metres at the start; converts photo-relative misses to metres.
    width_m = np.array([np.linalg.norm(_apply(init[k], np.array([[1.0, 0.5]]))[0]
                                       - _apply(init[k], np.array([[0.0, 0.5]]))[0]) for k in ids])

    m = len(ia)
    scale_a = (width_m[ia] / MATCH_SIGMA_M)[:, None]
    base_inv = np.linalg.inv(base)
    # Parameter p of a photo's correction D sits at row RC[p][0], column RC[p][1].
    RC = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (2, 0), (2, 1)]

    def corrections(x):
        d = x.reshape(n, 8)
        D = np.zeros((n, 3, 3))
        D[:, 0, :] = d[:, 0:3]
        D[:, 1, :] = d[:, 3:6]
        D[:, 2, :2] = d[:, 6:8]
        return D + np.eye(3)

    def match_terms(x):
        D = corrections(x)
        D_inv = np.linalg.inv(D)
        # Map photo b's point into photo a and measure the miss there, in units of
        # photo a's width. Measured in the canvas instead, shrinking every photo
        # would make every miss smaller, and the solver collapses the mosaic.
        P = D_inv[ia] @ base_inv[ia] @ base[ib]          # q = P @ D_b @ pb
        s_b = np.einsum("nij,nj->ni", D[ib], pb)
        q = np.einsum("nij,nj->ni", P, s_b)
        return D, D_inv, P, q

    def fun(x):
        D, _D_inv, _P, q = match_terms(x)
        r_match = (q[:, :2] / q[:, 2:3] - pa[:, :2]) * scale_a
        c = (base @ D) @ centre
        r_gps = (c[:, :2] / c[:, 2:3] - gps) / GPS_SIGMA_M
        r_persp = x.reshape(n, 8)[:, 6:8] / 0.3
        return np.concatenate([r_match.ravel(), r_gps.ravel(), r_persp.ravel()])

    def _divide(dq, q):
        mm = q[:, :2] / q[:, 2:3]
        return (dq[:, :2] - mm * dq[:, 2:3]) / q[:, 2:3]

    # Sparse layout: every residual pair (x, y) depends on 8 parameters of one or two photos.
    r_idx = np.arange(2 * m).reshape(m, 2)
    g_idx = 2 * m + np.arange(2 * n).reshape(n, 2)
    p_idx = 2 * m + 2 * n + np.arange(2 * n).reshape(n, 2)

    def jac(x):
        from scipy.sparse import coo_matrix
        D, D_inv, P, q = match_terms(x)
        rows, cols, vals = [], [], []
        for p, (r, c) in enumerate(RC):
            dq_b = P[:, :, r] * pb[:, c:c + 1]
            dq_a = -D_inv[ia][:, :, r] * q[:, c:c + 1]
            for dq, who in ((dq_b, ib), (dq_a, ia)):
                v = _divide(dq, q) * scale_a
                rows.append(r_idx.ravel()); cols.append(np.repeat(8 * who + p, 2)); vals.append(v.ravel())
        Hc = base @ D
        c3 = Hc @ centre
        for p, (r, c) in enumerate(RC):
            dc = base[:, :, r] * centre[c]
            v = _divide(dc, c3) / GPS_SIGMA_M
            rows.append(g_idx.ravel()); cols.append(np.repeat(8 * np.arange(n) + p, 2)); vals.append(v.ravel())
        for k, p in enumerate((6, 7)):
            rows.append(p_idx[:, k]); cols.append(8 * np.arange(n) + p); vals.append(np.full(n, 1 / 0.3))
        return coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                          shape=(2 * m + 4 * n, 8 * n)).tocsr()

    sol = least_squares(fun, np.zeros(8 * n), jac=jac, loss="soft_l1",
                        f_scale=3.0, max_nfev=50, x_scale="jac", tr_solver="lsmr")
    homs = lambda x: base @ corrections(x)
    Hs = homs(sol.x)
    return {k: Hs[pos[k]] for k in ids}


def align_by_content(images: list, h_gps: list, canvas_size_m: tuple[float, float]):
    """Return (homographies, metrics). Falls back to ``h_gps`` when not better."""
    metrics: dict = {"applied": False, "photos": len(images)}
    if len(images) < 2:
        return h_gps, metrics
    try:
        import cv2
        import scipy  # noqa: F401
    except ImportError:
        metrics["reason"] = "opencv/scipy unavailable"
        return h_gps, metrics

    T = np.diag([float(canvas_size_m[0]), float(canvas_size_m[1]), 1.0])
    T_inv = np.linalg.inv(T)
    h_m = [T @ H for H in h_gps]
    gps_c = np.array([_apply(H, np.array([[0.5, 0.5]]))[0] for H in h_m])

    pairs = _match_pairs(images, h_m, cv2)
    metrics["matched_pairs"] = len(pairs)
    if not pairs:
        metrics["reason"] = "no overlapping photos matched"
        return h_gps, metrics

    width_m = {k: float(np.linalg.norm(_apply(H, np.array([[1.0, 0.5]]))[0]
                                       - _apply(H, np.array([[0.0, 0.5]]))[0])) for k, H in enumerate(h_m)}
    progress.report(0.09, "Aligning photos")
    result = {k: h_m[k] for k in range(len(images))}
    gps_only = dict(result)
    for comp in _components(len(images), pairs.keys()):
        if len(comp) < 2:
            continue
        init = _initial_placement(set(comp), pairs, h_m, gps_c)
        ids = sorted(init)
        solved = _refine(ids, init, pairs, gps_c)
        # One round of outlier rejection: drop pairs that still disagree a lot
        # (false matches on repetitive ground) and solve again.
        res = _residual_stats(solved, pairs, width_m)
        if res:
            limit = max(3.0 * float(np.median(list(res.values()))), 2.0)
            bad = {p for p, v in res.items() if v > limit}
            if bad:
                kept = {p: v for p, v in pairs.items() if p not in bad}
                solved = _refine(ids, init, kept, gps_c)
        result.update(solved)

    before = _residual_stats(gps_only, pairs, width_m)
    after = _residual_stats(result, pairs, width_m)
    med_before = float(np.median(list(before.values())))
    med_after = float(np.median(list(after.values())))
    gps_shift = float(np.median([
        np.linalg.norm(_apply(result[k], np.array([[0.5, 0.5]]))[0] - gps_c[k]) for k in result
    ]))
    metrics.update({
        "seam_error_gps_m": round(med_before, 2),
        "seam_error_aligned_m": round(med_after, 2),
        "median_shift_from_gps_m": round(gps_shift, 1),
    })
    if not (med_after < 0.8 * med_before) or gps_shift > 3 * GPS_SIGMA_M:
        metrics["reason"] = "content alignment was not better than GPS placement"
        return h_gps, metrics
    metrics["applied"] = True
    return [T_inv @ result[k] for k in range(len(images))], metrics


def needs_content_alignment(rows: list[dict]) -> bool:
    """True when the photos carry no measured camera attitude (no gimbal yaw)."""
    if not rows:
        return False
    with_yaw = sum(1 for r in rows if r.get("gimbal_yaw") is not None)
    return with_yaw < len(rows) / 2
