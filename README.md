# value-estimate · A 股价值投资估算

面向**个人投资者**、**深挖单家公司**、覆盖**全 A 股**的内在价值估算工具。
核心纪律（见 `openspec/changes/value-estimate-a-share-valuation/design.md`）：

> 财务排雷前置闸 → 行业分流（金融/非金融）→ 多模型区间估值 + 反向 DCF → 安全边际买入价

## 快速开始

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/streamlit run app.py
```

浏览器打开 `http://localhost:8501`，左侧输入 6 位 A 股代码（如 `600519` / `600036`），
调整假设参数（g / WACC / 安全边际，均有本土化默认值），点击 **分析**。

## 估值逻辑

| 标的类型 | 主力模型 | 兜底 / 验证 |
|---|---|---|
| 非金融实业 | 两阶段 FCFF DCF | EPV（无增长地板）+ 反向 DCF（隐含增长率 g*） |
| 银行 | 剩余收益模型 RIM | 股利贴现 DDM |
| 保险 | P/内含价值(EV) | 降级 P-B |
| 券商 | P-B × 合理 ROE | — |

外层叠加 **PE/PB 历史分位**（温度计）与**安全边际买入价上限**。

## 数据与原则

- **数据源**：AKShare（免费、无 token，覆盖东财/同花顺/新浪），本地缓存规避限频。
- **信任免费数据、失败即报错**：不猜测/不近似/不手填数据；缺失或异常直接报错。
- **逐模型降级**：单个模型数据缺失只标该模型不可用，其余照常输出；高风险或核心数据整体失败时整页降级。
- **参数透明可调**：所有假设与数据来源在报告中列明；无风险利率实时取 10Y 国债。

> ⚠️ 估值必有误差，本工具给区间与隐含增长率供**判断**，非精确数字；财务排雷为风险提示，非造假定论。
> 低无风险利率环境下，银行等金融股的合理 P/B 对权益成本极敏感，建议手动上调 WACC 复核。

## 验证

```bash
PYTHONPATH=. .venv/bin/python tests/test_e2e.py
```
覆盖：非金融/银行真实样本跑通、排雷前置闸、参数校验、报错与逐模型降级。

## 部署到云端（Streamlit Community Cloud，免费，手机可用）

服务端跑 Python/akshare，手机浏览器当客户端访问——这是 Streamlit 应用上手机的标准方式。

**1. 推到 GitHub**（已 `git init` 并完成首次提交，分支 `main`）：

```bash
# 方式 A：用 gh CLI（需先 gh auth login）
gh repo create value-estimate --public --source=. --push

# 方式 B：网页建仓后手动推
#   先在 github.com 新建空仓库 value-estimate（不要勾 README）
git remote add origin https://github.com/<你的用户名>/value-estimate.git
git push -u origin main
```

**2. 在 Streamlit Community Cloud 部署**：

1. 打开 <https://share.streamlit.io>，用 GitHub 账号登录并授权。
2. 点 **Create app → Deploy a public app from GitHub**。
3. 选仓库 `value-estimate`、分支 `main`、主文件 `app.py`。
4. （Advanced settings）Python 版本选 **3.12**。
5. 点 **Deploy**，首次安装 akshare 依赖约需数分钟。
6. 得到公网地址，形如 `https://<名字>.streamlit.app`。

**3. 手机上用**：Chrome 打开该地址 → 菜单 **添加到主屏幕** → 得到 App 图标，点开即用。

> 免费层约 1GB 内存，个人深挖单股足够；akshare 首次冷启动稍慢属正常。
> 数据为公开财报、估值仅供研究，请勿据此直接交易。
