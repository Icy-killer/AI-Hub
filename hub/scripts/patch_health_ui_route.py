import pathlib

p = pathlib.Path('/Users/jiahu/AI-Hub/hub/modules/health/web/app.js')
s = p.read_text(encoding="utf-8")

# ══════════════════════════════════════════════════════════════
# ★ 2026-12-03：智能分流 —— 提问前先让后端决定该拉哪些角色
# ══════════════════════════════════════════════════════════════

# ① State 加字段
old = """  roleKeys: [],          // ★ 多选的角色"""
new = """  roleKeys: [],          // ★ 多选的角色
  // ★ 2026-12-03：智能分流 —— 后端按问题自动决定会诊角色
  autoTeam: [],          // [{key,name,emoji,title,reason,primary}]
  routing: false,        // 分流中"""
assert old in s
s = s.replace(old, new)

# ② 分流函数
old2 = """async function send() {
  const box = $('#askBox');
  if (!box) return;
  const q = box.value.trim();
  if (!q) return;
  box.value = '';
  S.messages.push({ type: 'user', text: q });
  render();
"""
new2 = """/* ★ 2026-12-03：智能分流 —— 问一句话，后端决定该谁上。
   原来要用户自己勾角色（首屏 543px 全是「谁来答」），
   现在**自动安排**，用户只管「问什么」。
   用户手动选过角色（roleKeys 非空）时，以用户的选择为准。 */
async function autoRouteTeam(q) {
  if (S.roleKeys.length) return;          // 用户已指定 → 不干预
  try {
    const r = await api('/api/team/route', {
      method: 'POST', body: { question: q },
    });
    S.autoTeam = (r && r.team) || [];
  } catch (e) {
    S.autoTeam = [];
  }
}

async function send() {
  const box = $('#askBox');
  if (!box) return;
  const q = box.value.trim();
  if (!q) return;
  box.value = '';
  S.messages.push({ type: 'user', text: q });
  render();

  // ★ 先分流（很快，纯本地规则），拿到主答角色
  S.routing = true;
  await autoRouteTeam(q);
  S.routing = false;
"""
assert old2 in s
s = s.replace(old2, new2)

# ③ 请求体带 role_key（用主答角色）
old3 = """      payload: {
        question: q, member_id: S.memberId,
        role: S.roleKey, session_id: S.sessionId,
      },"""
new3 = """      payload: {
        question: q, member_id: S.memberId,
        // ★ 2026-12-03：优先用「自动分流」出来的主答角色；
        //   用户手动选过就用手选的。
        role: (S.autoTeam.find(t => t.primary) || {}).key || S.roleKey,
        session_id: S.sessionId,
      },"""
assert old3 in s
s = s.replace(old3, new3)

p.write_text(s, encoding="utf-8")
print("✅ 前端智能分流已接入")
