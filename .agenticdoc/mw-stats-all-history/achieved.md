# MW stats 历史用量

## 系统行为变化

- AC-001 通过。--since all 查询已保留的历史，支持 --until 和其他过滤参数。
- AC-002 通过。省略时间参数时保留 7 天主窗口，key 和项目分组累计全部已保留历史。文本、HTML 和 JSON 均标明累计范围。

## 验收证据

- Codex 专项自验见 `evidence/codex-pm/self/1795149116650736500-vsgkdxen/result.json`，共 96 项通过。未进行独立复核。

## 遗留

- 仓库级 npm run check 被其他任务存档内的嵌套 Biome 配置拦截，该配置由所属任务处理。
