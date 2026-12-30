# 蒸馏万物skill

把书、长视频转写、播客、课程或访谈中的方法论蒸馏成一组可执行、可触发、可测试的 Agent Skill（拆书 / 知识蒸馏）。

## 版本与来源

- 本包版本与命名遵循本仓库规则：整数版本递增（见 `skill.json` 的 `version` 与 `name`），历史版本由仓库 Git 提交和顶层 `CHANGELOG.md` 记录。
- 基于开源项目 [kangarooking/cangjie-skill](https://github.com/kangarooking/cangjie-skill)（MIT 协议）二次维护，当前同步源码提交：`9ebc23b8733eca03b62d61e455a0dd1493828d1c`。

## 运行依赖

- Python 3.10+
- PyYAML（必需）：`python3 -m pip install pyyaml`
- jsonschema（schema / 回归检查）：`python3 -m pip install jsonschema`

完整目录（`methodology/`、`extractors/`、`templates/`、`scripts/`、`schemas/`、`benchmarks/` 等）需一并保留。

## 自检与测试

```sh
python3 scripts/cangjie.py doctor
python3 -m unittest discover -s tests -v
```
