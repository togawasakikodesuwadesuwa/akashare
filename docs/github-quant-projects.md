# GitHub 程序员量化项目清单

> 整理时间：2026-12-29
> 说明：按「综合框架 / A股专项 / Awesome 资源」分类汇总 GitHub 上量化交易方向的开源项目。
> 检索方式：GitHub API 返回 403（限流），改用 web_search 中英文关键词多轮检索并核对项目主页。

## 一、综合框架 / 交易平台（最经典）

| 项目 | 说明 |
|------|------|
| [vnpy/vnpy](https://github.com/vnpy/vnpy) | 国内最知名的 Python 量化交易平台开发框架，支持期货、股票、期权实盘，社区插件生态很大 |
| [microsoft/qlib](https://github.com/microsoft/qlib) | 微软开源的 AI 量化投资平台，重点是因子研究 + 机器学习，适合做 AI 选股 |
| [mementum/backtrader](https://github.com/mementum/backtrader) | 老牌 Python 回测框架，文档和策略示例很多，上手快 |
| [ricequant/rqalpha](https://github.com/ricequant/rqalpha) | 米筐开源的 Python 回测 + 交易框架，支持多品种 |
| [freqtrade/freqtrade](https://github.com/freqtrade/freqtrade) | 开源加密货币交易机器人，支持主流交易所 + Telegram 通知，实盘用得最多 |
| [akfamily/akquant](https://github.com/akfamily/akquant) | Rust + Python 的高性能量化研究与交易框架，回测/实盘同一套策略，内置 CTP 期货接口 |

## 二、A 股 / ETF 专项（近一两年较新）

- [linzhiqin2003/AShare](https://github.com/linzhiqin2003/AShare)：Rust 内核的全市场回测、因子算子、风险模型；内置 Alpha158 / Alpha101 / 国泰君安 191，覆盖 T+1、涨跌停、整手、红利税等 A 股规则
- [DorisLab/DoriBT](https://github.com/DorisLab/DoriBT)：A 股与 ETF 轻量高性能回测框架，Numba 加速，含完整交易记录，支持日线 / 1 分钟 / 5 分钟
- [MisakaMikoto128/china-astock-quant](https://github.com/MisakaMikoto128/china-astock-quant)：面向个人 A 股账户的端到端脚手架，AKShare 数据 → 事件驱动回测 → 网格搜索 → 模拟盘 → QMT/easytrader 实盘
- [tiantianlaolao/astock-backtest-engine](https://github.com/tiantianlaolao/astock-backtest-engine)：85 个信号原子 + 13 个经典策略 + 3 种回测引擎，向量化 + Numba 加速

## 三、Awesome 资源清单

- [wilsonfreitas/awesome-quant](https://github.com/wilsonfreitas/awesome-quant)：量化金融库/包/资源的总目录，覆盖 Python/R/Julia/Java 等
- [leoncuhk/awesome-quant-ai](https://github.com/leoncuhk/awesome-quant-ai)：AI / 机器学习在量化投资与交易策略上的资源
- [PhoenixYin13/awesome-quant-econophysics](https://github.com/PhoenixYin13/awesome-quant-econophysics)：中英双语，约 237 条资源，含教材、论文、代码、数据、求职
- [ernie55ernie/awesome-quant](https://github.com/ernie55ernie/awesome-quant)：量化研究、系统化交易、市场微观结构的资源清单（较新）

## 四、选型建议

- **学习回测原理**：从 backtrader / RQAlpha 入手，文档和示例最友好。
- **做 AI 选股 / 因子研究**：看 microsoft/qlib。
- **A 股实盘**：vnpy（社区大、插件多）或 china-astock-quant（轻量、贴个人账户）。
- **只想看全貌**：先读 awesome-quant 目录。
