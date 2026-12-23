"""Pure-NumPy Google GNM v4 (`gnm_body.npz` + `gnm_head.npz` + `gnm_openxr_head.npz`) loader,
SHA-256 verifier, identity sampler, and OpenXR(68) -> PCA(383) -> Mandarin Viseme/Expression mapper.

Runs cleanly inside BOTH standard Python (`~/Reelduct/venv`) AND Blender 5.3's embedded Python 3.13
with zero TensorFlow/JAX dependencies!
"""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

GNM_HF_BASE = "https://huggingface.co/google/gnm-v4/resolve/main/v4_0"

GNM_V4_FILES: dict[str, dict[str, str]] = {
    "gnm_body.npz": {
        "url": f"{GNM_HF_BASE}/gnm_body.npz",
        "sha256": "262c7a3ff1a3b28926b3b251324a58c465eace7a8d1950c9da28f41db3556353",
    },
    "gnm_head.npz": {
        "url": f"{GNM_HF_BASE}/gnm_head.npz",
        "sha256": "89bfb586614cf9baf7afbbe552877d6e96ea9d1877117fb8d01ebca0b0a2fc44",
    },
    "gnm_openxr_head.npz": {
        "url": f"{GNM_HF_BASE}/gnm_openxr_head.npz",
        "sha256": "92b12b276fa9612c529ff58ff68847691ba31ec3551f498f8f7e32a5dc544229",
    },
}

# 15 Mandarin Viseme Blendshapes mapped to verified Google GNM OpenXR 68 blendshape names
MANDARIN_VISEME_RECIPES: dict[str, dict[str, float]] = {
    "viseme_sil": {},
    # b / p / m — crisp bilabial closure
    "viseme_PP": {"lips_toward": 0.95, "lip_pressor_l": 0.80, "lip_pressor_r": 0.80},
    # f — upper teeth gently touching lower lip
    "viseme_FF": {
        "lip_suck_lb": 0.72,
        "lip_suck_rb": 0.72,
        "upper_lip_raiser_l": 0.35,
        "upper_lip_raiser_r": 0.35,
        "jaw_drop": 0.14,
    },
    # th / interdental
    "viseme_TH": {"jaw_drop": 0.24, "tongue_out": 0.35, "lower_lip_depressor_l": 0.22, "lower_lip_depressor_r": 0.22},
    # d / t / l — alveolar tap
    "viseme_DD": {"jaw_drop": 0.26, "tongue_up": 0.65, "lip_stretcher_l": 0.15, "lip_stretcher_r": 0.15},
    # g / k / h — velar opening
    "viseme_kk": {"jaw_drop": 0.38, "lower_lip_depressor_l": 0.25, "lower_lip_depressor_r": 0.25},
    # zh / ch / sh / j / q / x — palatal / retroflex funnel
    "viseme_CH": {
        "jaw_drop": 0.28,
        "lip_funneler_lb": 0.45,
        "lip_funneler_lt": 0.45,
        "lip_funneler_rb": 0.45,
        "lip_funneler_rt": 0.45,
        "tongue_up": 0.40,
    },
    # z / c / s — sibilant wide slight opening
    "viseme_SS": {
        "jaw_drop": 0.14,
        "lip_stretcher_l": 0.48,
        "lip_stretcher_r": 0.48,
        "upper_lip_raiser_l": 0.18,
        "upper_lip_raiser_r": 0.18,
    },
    # n — nasal alveolar
    "viseme_nn": {"jaw_drop": 0.20, "tongue_up": 0.55, "lips_toward": 0.15},
    # r / er — retroflex rounded
    "viseme_RR": {
        "jaw_drop": 0.28,
        "lip_pucker_l": 0.38,
        "lip_pucker_r": 0.38,
        "tongue_up": 0.45,
    },
    # a / ai / ao / an / ang — wide open vowel
    "viseme_aa": {
        "jaw_drop": 0.78,
        "lower_lip_depressor_l": 0.42,
        "lower_lip_depressor_r": 0.42,
        "upper_lip_raiser_l": 0.22,
        "upper_lip_raiser_r": 0.22,
    },
    # e / ei / en / eng — mid-open neutral vowel
    "viseme_E": {
        "jaw_drop": 0.46,
        "lip_stretcher_l": 0.35,
        "lip_stretcher_r": 0.35,
        "lip_corner_puller_l": 0.18,
        "lip_corner_puller_r": 0.18,
    },
    # i / in / ing — narrow spread vowel
    "viseme_ih": {
        "jaw_drop": 0.22,
        "lip_stretcher_l": 0.62,
        "lip_stretcher_r": 0.62,
        "lip_corner_puller_l": 0.30,
        "lip_corner_puller_r": 0.30,
    },
    # o / ou / ong — rounded open vowel
    "viseme_oh": {
        "jaw_drop": 0.56,
        "lip_funneler_lb": 0.62,
        "lip_funneler_lt": 0.62,
        "lip_funneler_rb": 0.62,
        "lip_funneler_rt": 0.62,
        "lip_pucker_l": 0.42,
        "lip_pucker_r": 0.42,
    },
    # u / ü / un — tight rounded vowel
    "viseme_ou": {
        "jaw_drop": 0.28,
        "lip_pucker_l": 0.85,
        "lip_pucker_r": 0.85,
        "lip_funneler_lb": 0.52,
        "lip_funneler_lt": 0.52,
        "lip_funneler_rb": 0.52,
        "lip_funneler_rt": 0.52,
    },
}

# 8 semantic expressions + independent left/right blink
SEMANTIC_EXPRESSION_RECIPES: dict[str, dict[str, float]] = {
    "expr_smile": {
        "lip_corner_puller_l": 0.68,
        "lip_corner_puller_r": 0.68,
        "cheek_raiser_l": 0.55,
        "cheek_raiser_r": 0.55,
        "dimpler_l": 0.25,
        "dimpler_r": 0.25,
    },
    "expr_warm": {
        "lip_corner_puller_l": 0.42,
        "lip_corner_puller_r": 0.42,
        "cheek_raiser_l": 0.35,
        "cheek_raiser_r": 0.35,
        "inner_brow_raiser_l": 0.18,
        "inner_brow_raiser_r": 0.18,
    },
    "expr_serious": {
        "brow_lowerer_l": 0.55,
        "brow_lowerer_r": 0.55,
        "lid_tightener_l": 0.35,
        "lid_tightener_r": 0.35,
        "lip_tightener_l": 0.25,
        "lip_tightener_r": 0.25,
    },
    "expr_curious": {
        "inner_brow_raiser_l": 0.48,
        "outer_brow_raiser_l": 0.55,
        "inner_brow_raiser_r": 0.22,
        "upper_lid_raiser_l": 0.25,
        "upper_lid_raiser_r": 0.25,
    },
    "expr_excited": {
        "lip_corner_puller_l": 0.78,
        "lip_corner_puller_r": 0.78,
        "cheek_raiser_l": 0.60,
        "cheek_raiser_r": 0.60,
        "inner_brow_raiser_l": 0.42,
        "inner_brow_raiser_r": 0.42,
        "outer_brow_raiser_l": 0.38,
        "outer_brow_raiser_r": 0.38,
        "upper_lid_raiser_l": 0.25,
        "upper_lid_raiser_r": 0.25,
    },
    "expr_brow_up": {
        "inner_brow_raiser_l": 0.65,
        "inner_brow_raiser_r": 0.65,
        "outer_brow_raiser_l": 0.55,
        "outer_brow_raiser_r": 0.55,
    },
    "expr_brow_down": {
        "brow_lowerer_l": 0.70,
        "brow_lowerer_r": 0.70,
    },
    "expr_blink_l": {"eyes_closed_l": 1.0},
    "expr_blink_r": {"eyes_closed_r": 1.0},
}

MANDARIN_VISEME_NAMES = tuple(MANDARIN_VISEME_RECIPES.keys())
SEMANTIC_EXPRESSION_NAMES = tuple(SEMANTIC_EXPRESSION_RECIPES.keys())


def gnm_to_blender_coords(arr: np.ndarray) -> np.ndarray:
    """Convert GNM Y-up (+Z forward) coordinates to Blender Z-up (-Y forward) via right-handed +90deg X rotation."""
    out = np.empty_like(arr, dtype=np.float32)
    out[..., 0] = arr[..., 0]
    out[..., 1] = -arr[..., 2]
    out[..., 2] = arr[..., 1]
    return out


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def gnm_weights_status(gnm_cache_dir: Path) -> dict[str, Any]:
    v4_dir = gnm_cache_dir / "v4_0"
    present = [fname for fname in GNM_V4_FILES if (v4_dir / fname).is_file()]
    ready = all((v4_dir / fname).is_file() for fname in GNM_V4_FILES)
    return {
        "ready": ready,
        "cache_dir": str(v4_dir),
        "models": present,
        "missing": [fname for fname in GNM_V4_FILES if fname not in present],
    }


def ensure_gnm_v4_weights(gnm_cache_dir: Path, *, verify_sha256: bool = True) -> dict[str, Path]:
    """Ensure all 3 official Apache 2.0 `google/gnm-v4` `.npz` archives are cached and verified."""
    v4_dir = gnm_cache_dir / "v4_0"
    v4_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for fname, meta in GNM_V4_FILES.items():
        dest = v4_dir / fname
        if dest.is_file() and dest.stat().st_size > 1024:
            paths[fname] = dest
            continue
        tmp = dest.with_suffix(".npz.part")
        try:
            urllib.request.urlretrieve(meta["url"], tmp)
            if verify_sha256:
                actual = _sha256_file(tmp)
                if actual != meta["sha256"]:
                    raise RuntimeError(f"GNM weight SHA-256 mismatch for {fname}: {actual} != {meta['sha256']}")
            tmp.replace(dest)
            paths[fname] = dest
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return paths


def sample_gnm_body_identity(
    body_data: Any,
    *,
    gender: str = "female",
    height_bias: float = 0.0,
    build_bias: float = 0.0,
    seed: int = 42,
) -> np.ndarray:
    """Sample a clean, natural, proportionate 352-dim GNM Body identity vector."""
    id_names = [str(x) for x in body_data["identity_names"]]
    dim = len(id_names)
    identity = np.zeros((dim,), dtype=np.float32)
    rng = np.random.default_rng(int(seed))

    skel_idx = [i for i, n in enumerate(id_names) if n.startswith("skel_")]
    body_idx = [i for i, n in enumerate(id_names) if n.startswith("body_")]
    face_idx = [i for i, n in enumerate(id_names) if n.startswith("face_")]
    hand_idx = [i for i, n in enumerate(id_names) if n.startswith("hand_")]

    # 1. Correlated skeletal proportions via official `skeletal_pca_mapping`
    if skel_idx and "skeletal_pca_mapping" in body_data:
        mapping = np.asarray(body_data["skeletal_pca_mapping"], dtype=np.float32)
        if mapping.shape == (len(skel_idx), len(skel_idx)):
            z_skel = rng.standard_normal(len(skel_idx)).astype(np.float32) * 0.28
            # Gentle height adjustment along PC0 (primary overall stature axis)
            g_height = -0.35 if gender == "female" else (0.35 if gender == "male" else 0.0)
            z_skel[0] += float(np.clip(g_height + height_bias, -1.2, 1.2))
            skel_deltas = z_skel @ mapping
            identity[skel_idx] = np.clip(skel_deltas, -0.14, 0.14)

    # 2. Gentle body & facial identity residuals (kept well within +-1.2 sigma for natural human appearance)
    if body_idx:
        z_body = rng.standard_normal(len(body_idx)).astype(np.float32) * 0.30
        if len(z_body) > 0:
            z_body[0] += float(np.clip(build_bias, -1.0, 1.0)) * 0.45
        identity[body_idx] = np.clip(z_body, -1.2, 1.2)

    if face_idx:
        z_face = rng.standard_normal(len(face_idx)).astype(np.float32) * 0.32
        identity[face_idx] = np.clip(z_face, -1.2, 1.2)

    if hand_idx:
        identity[hand_idx] = np.clip(rng.standard_normal(len(hand_idx)).astype(np.float32) * 0.20, -0.8, 0.8)

    return identity


def evaluate_gnm_body_rest_pose(
    body_data: Any,
    identity: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute rest-pose vertices `(V, 3)` and joint positions `(J, 3)` in Blender Z-up coordinates."""
    verts = np.asarray(body_data["template_vertex_positions"], dtype=np.float32).copy()
    joints = np.asarray(body_data["template_joint_positions"], dtype=np.float32).copy()

    if identity is not None and len(identity) > 0:
        id_vec = np.asarray(identity, dtype=np.float32)
        v_basis = np.asarray(body_data["vertex_identity_basis"], dtype=np.float32)
        j_basis = np.asarray(body_data["joint_identity_basis"], dtype=np.float32)
        n = min(len(id_vec), v_basis.shape[0])
        verts = verts + np.tensordot(id_vec[:n], v_basis[:n], axes=(0, 0))
        nj = min(len(id_vec), j_basis.shape[0])
        joints = joints + np.tensordot(id_vec[:nj], j_basis[:nj], axes=(0, 0))

    # Plant lowest foot vertex cleanly at Y=0 in GNM space before rotating to Blender Z-up
    min_y = float(verts[:, 1].min())
    verts[:, 1] -= min_y
    joints[:, 1] -= min_y

    return gnm_to_blender_coords(verts), gnm_to_blender_coords(joints)


def compute_openxr_to_pca_matrix(
    head_data: Any,
    openxr_data: Any,
    *,
    lambda_reg: float = 1e-4,
    cache_path: Path | None = None,
) -> tuple[list[str], np.ndarray]:
    """Compute exact `(N_pca, N_openxr)` conversion matrix from OpenXR semantic blendshapes to GNM PCA basis."""
    oxr_names = [str(x) for x in openxr_data["expression_names"]]
    pca_dim = int(head_data["expression_basis"].shape[0])
    oxr_dim = len(oxr_names)

    if cache_path and cache_path.is_file():
        try:
            cached = np.load(cache_path)
            if cached.shape == (pca_dim, oxr_dim):
                return oxr_names, cached.astype(np.float32)
        except Exception:
            pass

    vg_h = [str(x) for x in head_data["vertex_group_names"]]
    if "upper_teeth_and_gums" in vg_h:
        mask = np.asarray(head_data["vertex_groups"][vg_h.index("upper_teeth_and_gums")]) < 0.5
    else:
        mask = np.ones(head_data["template_vertex_positions"].shape[0], dtype=bool)

    S = np.asarray(openxr_data["expression_basis"][:, mask, :], dtype=np.float32).reshape(oxr_dim, -1).T  # (3V', O)
    T = np.asarray(head_data["expression_basis"][:, mask, :], dtype=np.float32).reshape(pca_dim, -1).T    # (3V', P)
    # Solve (T^T T + lambda I) W = T^T S -> W has shape (P, O)
    gram = (T.T @ T).astype(np.float64) + float(lambda_reg) * np.eye(pca_dim, dtype=np.float64)
    rhs = (T.T @ S).astype(np.float64)
    W = np.linalg.solve(gram, rhs).astype(np.float32)

    if cache_path:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.save(cache_path, W)
        except Exception:
            pass
    return oxr_names, W


def compute_mandarin_viseme_and_expression_deltas(
    body_data: Any,
    head_data: Any,
    openxr_data: Any,
    *,
    cache_dir: Path | None = None,
) -> dict[str, np.ndarray]:
    """Compute Blender Z-up `(V, 3)` shape-key displacement deltas for 15 Mandarin visemes + 8 expressions + blinks."""
    cache_mat = (cache_dir / "openxr_to_pca_v4.npy") if cache_dir else None
    oxr_names, W_pca_oxr = compute_openxr_to_pca_matrix(head_data, openxr_data, cache_path=cache_mat)
    oxr_idx = {name: i for i, name in enumerate(oxr_names)}

    body_expr_basis = np.asarray(body_data["expression_basis"], dtype=np.float32)  # (P, V, 3)
    n_pca = min(W_pca_oxr.shape[0], body_expr_basis.shape[0])
    num_verts = int(body_expr_basis.shape[1])

    all_recipes: dict[str, dict[str, float]] = {**MANDARIN_VISEME_RECIPES, **SEMANTIC_EXPRESSION_RECIPES}
    deltas_blender: dict[str, np.ndarray] = {}

    for key_name, recipe in all_recipes.items():
        if not recipe:
            deltas_blender[key_name] = np.zeros((num_verts, 3), dtype=np.float32)
            continue
        oxr_vec = np.zeros((len(oxr_names),), dtype=np.float32)
        for comp_name, weight in recipe.items():
            idx = oxr_idx.get(comp_name)
            if idx is not None:
                oxr_vec[idx] = float(weight)
        pca_vec = W_pca_oxr[:n_pca] @ oxr_vec  # (n_pca,)
        disp_gnm = np.tensordot(pca_vec, body_expr_basis[:n_pca], axes=(0, 0)).astype(np.float32)
        deltas_blender[key_name] = gnm_to_blender_coords(disp_gnm)

    return deltas_blender
