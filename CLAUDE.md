# VPSVector

遵循 AGENTS.md 的采集与发布约定。配置和公开验证标签由 .ilang/site.ilang 管理。
scraper.py 调用 plans.py 采集具体套餐，data/offers.json 保存完整快照。
build.py 使用 templates/ 输出 site/，其中 deals/<服务商>/index.html 为规范详情页，
原有长链接由 site/_redirects 迁移。site/ 是此仓库定时任务维护的发布产物。
运行 python test_site.py 检查网页、价格、站点验证标签和跳转。禁止将账户凭据写入仓库。
