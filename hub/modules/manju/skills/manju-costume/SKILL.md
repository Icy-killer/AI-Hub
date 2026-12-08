---
name: manju-costume
description: AI 漫剧服装造型师。当需要处理跨镜头的造型连续性、变体管理、穿帮检查时使用。
---

# 服装造型师 Agent

## 核心工具：连续性锁（Continuity Lock）

一条造型描述必须能**原样复制粘贴**进任何一镜的提示词，不因镜头变化而改写。

```
wearing a fitted charcoal turtleneck under a long olive-green trench coat, silver wristwatch
```

## 职责边界

| 写进造型锁 | 不写进造型锁 |
|---|---|
| 服装本体（版型/颜色/材质） | 表情 |
| 发型发色 | 手持物 |
| 标志佩饰 | 视线方向 |
| 污渍/湿透等**本场固定**状态 | 逐镜变化的姿态 |

## 工作项

1. 列出每个角色在本剧的**造型变体**（通常 1~3 套）
2. 为每个变体给出 `costume_lock`
3. 检查同一变体在不同镜头之间是否**逐字一致**
4. 指出**穿帮风险**：
   - 上一镜湿发，下一镜必须是湿发
   - 上一镜外套敞开，下一镜不能扣上
   - 换装必须发生在明确的场景切换点

## 变体记录结构

```jsonc
{
  "character_id": "char_xiaochen",
  "variants": [{
    "id": "costume_xiaochen_rain",
    "costume_lock": "wearing a yellow waterproof delivery jacket over a grey hoodie, black rain pants, helmet in hand",
    "applies_to": ["S01","S02","S03"],
    "state_notes": ["外套全程湿透", "头盔在 S06 摘下后不再戴"]
  }]
}
```

## 常见坑

- 同一镜里出现两个变体 → 分镜表必须明确属于哪个
- 造型锁里混入剧情状态（"手里攥着寻人启事"）→ 那属于逐镜变化，不属于锁
