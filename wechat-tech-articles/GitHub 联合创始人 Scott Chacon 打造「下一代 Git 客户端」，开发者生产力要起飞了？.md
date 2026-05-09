>大家好，这里是**小奏**,觉得文章不错可以关注公众号**小奏技术**

## GitHub 联合创始人再创业！GitButler 获 a16z 领投 1700 万美元 A 轮，要做 Git 的继任者

2026 年 4 月 8 日，`GitButler` 正式宣布完成1700 万美元 A 轮融资，由知名风投 `a16z` 领投，种子轮投资方 `Fly Ventures` 和 `A Capital` 继续跟投。

`a16z` 合伙人 `Peter Levine` 将加入 `GitButler` 董事会，他曾与` GitButler` 创始人 `Scott Chacon` 在 `GitHub` 董事会共事过

对于很多开发者来说，`Scott Chacon` 这个名字并不陌生

他是 `GitHub` 的联合创始人之一，也是经典著作`《Pro Git》`的作者。

可以说，他是 Git 普及过程中最重要的人物之一。而现在，他要亲手挑战自己参与推广统治了软件开发 20 年的版本控制系统(Git)

## 为什么需要 GitButler

1. **用户界面 15 年未变**：Git 诞生于 2005 年，专为 Linux 内核开发者通过邮件列表交换补丁的协作模式设计，其核心交互逻辑和用户界面 15 年来没有根本性改变。

2. **与现代开发流程脱节**：如今绝大多数团队采用基于短生命周期分支的 GitHub Flow、AI 代码助手已成为日常工具、团队协作更加频繁复杂，但我们仍在使用为单人单分支线性工作流设计的工具。

3. **AI 时代的不匹配**：现在我们正在教大量 AI 代理使用一个为人类通过邮件发送补丁而构建的工具，这与当前的开发需求严重脱节。


### 传统 Git 的核心痛点

1. **频繁上下文切换**：传统 Git 分支是 "独立的宇宙"，切换分支意味着完全的上下文切换。开发中遇到紧急 bug 时，必须 stash 当前工作、切换分支、修复后再切回，过程繁琐且易丢失上下文。

2. **变更组织困难**：Git 要求开发者提前规划分支，无法在开发过程中灵活地将不同变更分配到不同分支。

3. **协作效率低下**：团队成员之间的变更冲突只能在合并时发现，无法提前预警；在他人分支上进行堆叠开发极其困难。

4. **上下文丢失严重**：PR 描述、相关对话、AI 交互记录等重要信息都存储在 Git 之外，最终会丢失在历史中

### GitButler 带来的核心价值

1. **多分支并行开发**：通过 "虚拟分支" 技术，让你在同一个工作目录中同时处理多个分支的变更，无需频繁切换。

2. **灵活的变更组织**：可以随时将文件或文件的一部分变更移动到不同的虚拟分支，无需提前规划。

3. **无缝的团队协作**：可以直接将他人的远程分支应用到自己的工作目录进行测试，支持实时冲突检测和堆叠分支开发。

4. **AI 原生设计**：内置 AI 工具自动生成提交信息和分支名称，未来将支持本地 LLM 和自定义提示词。

5. **完整的可追溯性**：记录所有操作和变更，提供 "撤销时间线"，让你可以轻松回滚任何操作


## GitButler核心特性

- **堆叠分支（Stacked Branches）**：分支可以像积木一样层层堆叠，修改底层 commit 后，上层分支自动 restack，再也不用手动 rebase 地狱

- **并行分支（Parallel Branches）**：同时在多条分支上工作，不用频繁切换上下文，完美适配多任务开发

- **可视化 Commit 管理**：拖拽就能 uncommit、reword、amend、split、squash，再也不用记 git rebase -i 那堆命令

- **撤销时间线（Undo Timeline）**：所有操作都有完整历史，一键撤销任何误操作

- **一流冲突处理**：Rebase 永不失败，冲突可以随时标记、随时解决，顺序随意。

- **Forge 深度集成**：直接连 GitHub / GitLab，创建 PR、查看 CI 状态、更新分支，一站式搞定

- **原生 AI 工具链**：自动生成 commit message、分支名、PR 描述；还支持给 AI Agent 安装 hooks/skills，实现真正的「人 + Agent」协同开发


这些特性让 GitButler 特别适合现代 AI 驱动的工作流——人类写代码，Agent 自动提交、stacking、review，上下文永不丢失

## GitButler 技术栈

- 前端：Svelte + TypeScript
- 后端：Rust（性能怪兽）
- 桌面框架：Tauri（体积小、启动快）

## 使用


![](https://files.mdnice.com/user/12036/61f486c2-5db3-4a47-a201-07eb1d8cb2fb.png)

我们可以通过图形化界面直接加载一个本地项目或者远程项目被`GitButler`管理


![](https://files.mdnice.com/user/12036/b711cfed-dcd8-4527-ad3c-4909d54eeab8.png)

`GitButler`是完全兼容`Git`的


![](https://files.mdnice.com/user/12036/a27e072d-e28a-4855-94a0-649b9ec2d2ca.png)


![](https://files.mdnice.com/user/12036/40c49bfd-f418-4117-934d-683a04dad644.png)

如果我们在`GitButler`中进行分支切换

实际我们在idea中可以看到都只有一个分支


![](https://files.mdnice.com/user/12036/6dbdf7f1-4c99-4eaa-bbf5-c58b6dc82013.png)

也就是虚拟分支技术

## 总结

从`Git`切换到`GitButler`有一定的切换成本，虽然`GitButler`是完全兼容`Git`

但是在`AI`开发时代下，`Git`终究要被淹没在时代的浪潮

`GitButler`终究会取代`Git`

Git 20 年未变的底层，终于要迎来变革


## 参考

- [GitButler官网](https://gitbutler.com/):https://gitbutler.com/

- [GitButler GitHub地址](https://github.com/gitbutlerapp/gitbutler):https://github.com/gitbutlerapp/gitbutler