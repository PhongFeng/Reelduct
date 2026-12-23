# GNM Body 服装防穿模配方、场景模板与动作白名单

## 1. 零穿模绑骨服装最佳配方（复制躯干壳层法）
直接复制 `GNM_Body_<id>` 的躯干/上臂区域网格（保留完整的 64 关节 `vertex_groups` 与 `ARMATURE` 修改器，移除 Shape Keys，再加 `SOLIDIFY` 厚度 `0.012m` + `SUBSURF`）即可天然拥有 100% 精准的骨骼变形权重，挥手、指屏绝不穿模：
```python
body = bpy.data.objects[f"GNM_Body_{avatar_id}"]
arm = bpy.data.objects[f"GNM_Armature_{avatar_id}"]
shirt = body.copy()
shirt.data = body.data.copy()
shirt.name = f"Outfit_Shirt_{avatar_id}"
rk.link_to_collection(shirt, f"Avatar_{avatar_id}")
# 清除形态键（衣服无需面部口型）
shirt.shape_key_clear()
# 仅保留躯干+肩袖多边形 (z 在 0.78 ~ 1.39m 且非手掌/头颈)
import bmesh
bm = bmesh.new()
bm.from_mesh(shirt.data)
to_del = []
for f in bm.faces:
    c = f.calc_center_median()
    if c.z > 1.385 or c.z < 0.76 or abs(c.x) > 0.46:
        to_del.append(f)
bmesh.ops.delete(bm, geom=to_del, context="FACES")
bm.to_mesh(shirt.data)
bm.free()
shirt.data.materials.clear()
shirt.data.materials.append(rk.make_pbr_material("ShirtFabric", base_color=(0.92, 0.94, 0.97), roughness=0.68))
sol = shirt.modifiers.new("Thickness", "SOLIDIFY")
sol.thickness = 0.014
sol.offset = 1.0  # 严格向外膨胀避免穿模
```
可在领口 `z≈1.38m` 叠加一条绑定到 `spine_3` 的翻领环，或在胸口添加绑定到 `spine_3` 的小领夹麦 / 西装翻领增强层次感！

## 2. 20 种内置手势白名单 (`actions[].type`)
- 问候开场：`wave_right_hand`, `wave_both_hands`, `welcome_spread`
- 讲解强调：`open_palms_explain`, `both_hands_emphasize`, `palm_up_present`, `lean_forward_engage`
- 指向交互（配合 `target: "display_01"`）：`point_right_hand`, `point_left_hand`, `turn_to`
- 列举计数：`count_one`, `count_two`, `count_three`
- 情绪与微动作：`nod_head`, `shake_head_gentle`, `think_chin`, `tilt_head_curious`, `shrug_gentle`, `heart_gesture`, `hands_together_rest`

## 3. 5 种内置摄影机运镜 (`camera`)
- `medium_shot`：标准半身演播室机位（推荐默认）
- `close_up`：近景表情与口型特写
- `slow_push_in`：随重点台词缓慢推进聚焦
- `gentle_pan`：轻柔横向平移展示大屏与人物关系
- `side_angle_cut`：侧 22° 副机位切镜增加节目录制感
