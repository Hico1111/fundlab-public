# 定投研究所 · FundLab

中文 Streamlit 基金研究应用。包含行情、持仓体检、费率、定投回测、模型实验室、新手学院与组合优化。

**本项目仅用于编程学习、公开数据整理、投资教育与历史策略回测，不构成任何投资建议，也不承诺预测准确或盈利。** 历史表现不代表未来，基金净值并非盘中成交价。QDII 公布可能滞后。请以产品正式公告为准。

[访客使用说明](GUIDE.md) · [隐私清单](PRIVACY.md) · [MIT 代码许可](LICENSE) · [更新任务](.github/workflows/snapshot.yml)

## 本地运行

使用 Python 3.12，在仓库根目录运行以下命令。

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address=127.0.0.1
```

Windows PowerShell 使用 .venv\Scripts\Activate.ps1 激活。macOS 需要 OpenMP，若使用 Anaconda 的运行库，可设置 DYLD_FALLBACK_LIBRARY_PATH=/opt/anaconda3/lib。Linux 系统依赖见 packages.txt。

## 公开部署与维护

1. 使用 main 分支，在 Actions 找到「公开净值与模型周报」，点 Run workflow 可手动试跑。任务使用仓库自带的 GITHUB_TOKEN，需要 contents 写权限及允许机器人推送 main 的仓库规则。无需个人令牌。
2. 在 https://share.streamlit.io/ 使用 GitHub 登录，选择 Create app 和 GitHub 部署。选本仓库、main、app.py，在 Advanced settings 选择 Python 3.12，部署公开应用。不要在云端设置 FUNDLAB_LOCAL_LIVE。
3. 用未登录浏览器验证访问。请勿分享 localhost。应用休眠后首次启动可能较慢。若任务失败，检查 Actions 日志、写权限与数据源，再按需重试。
4. 工作日北京时间 16:37、22:37 运行，周五晚间另做一次滚动训练，输出聚合评分、训练日期与模型参数，不加载外部模型文件。GitHub 调度可能延迟，按周一至五执行，法定假期也可能触发。长期无活动时请检查任务是否被暂停。
5. refresh.py 用 AKShare 的 fund_name_em 精确核对产品，再串行调用 fund_open_fund_info_em。单轮间隔3秒，超时35秒，对明确限流停止。更新失败保留旧值。data/index.json 的检查时间不等于净值日期。部分失败会提交可用更新并报告失败。网页读取版本化快照，不因访问人数增加而增加行情请求。数据源可自行限制访问，不保证零限流。
6. 维护者可运行 python refresh.py --train、python -m unittest -v 和 python check_public.py。仅在本机设置 FUNDLAB_LOCAL_LIVE=1 可开启原在线功能。新增标的需同时审核 refresh.py 的精确简称、.gitignore 和新快照。严禁将个人文件放入 data。

## 研究边界

日增长率与净值变化可能因分红、折算或来源异常不同，实验室要求选定口径。周报固定采用来源日增长率，披露时间默认延后两期18点。四折扩展窗口隔离20期并再次核对标签成熟时间。日收益按252期年化，预算期初到账，期末模拟赎回。费率与限购为用户设定，未完整还原历次公告、份额冻结及交易确认。相关性与优化均为历史统计。更多假设详见页面。

MIT 适用于本项目原创代码。第三方依赖和公开数据各自保留原有权利，使用与再分发前须核对数据源条款。[AKShare 公募基金接口说明](https://akshare.akfamily.xyz/data/fund/fund_public.html)
