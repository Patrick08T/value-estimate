"""value-estimate：A 股价值投资估值工具（个人投资者、深挖单家、覆盖全 A 股）。

分层流水线（design 决策 1）：
    数据接入(data) → 财务排雷(screening) → 行业分流+估值(valuation) → 报告(report)
参数本土化默认 + 可调(params)。交付为 Streamlit 应用(app.py，design 决策 6)。
"""

__version__ = "0.1.0"
