
### 🎯 你是否也在和 AI “斗智斗勇”？

在使用 AI 编写代码时，很多开发者都会遇到一个让人头疼的痛点：**AI 太喜欢“自由发挥”了。**

你让它写个接口，它给你搞出一套过时的 `@Autowired` 注入；

你让它写个查询，它直接在代码里硬编码字段名。

结果就是，AI 生成的代码不仅偏离了项目原本的架构规范，甚至还需要你花大量时间去 review 和重构。

**AI 就像一个极其聪明但完全不守规矩的实习生。** 那么，如何才能彻底驯服它？

Cursor 官方给出的终极答案就是：**Cursor Rules**。

---

### 💡 用 Cursor Rules 建立你的架构“宪法”

Cursor Rules 是 Cursor 为了解决“AI 代码失控”而引入的核心功能。它允许开发者为 AI（如 Cursor Agent 或 Chat）设定**明确的行为规范和项目上下文**。

通过注入这些规则，你可以强制定向指导 AI 遵循特定的架构模式、代码风格和工作流，从而获得完全可控、符合预期的硬核编码体验。

根据作用范围，Cursor 的规则体系可以分为四大类：

* 📂 **项目规则 (Project Rules)：** 存储在特定项目内部（`.cursor/rules`），跟随代码库进行 Git 版本控制，团队共享，仅对当前项目生效。
* 👤 **用户规则 (User Rules)：** 针对你个人的全局规则。无论打开什么项目都生效，适合设置私人偏好（如“必须用中文回复”、“解释尽量简短”）。
* 👥 **团队规则 (Team Rules)：** 适用于整个团队或组织的规则，便于在团队内统一代码风格和协作规范。
* 🌐 **远程规则 (Remote Rules)：** 直接从外部 GitHub 仓库（开源社区或公司内部私有库）拉取并同步，完美复用最佳实践。

---

### 🤿 Rule原理

Cursor Rules 的底层工作原理，其实就是**上下文的精准注入**。

当你在对话框中向 AI 提问或要求生成代码时，Cursor 会根据当前激活的文件、目录路径或触发条件，自动从后台筛选出相关的规则，并作为“系统提示词（System Prompt）”悄悄注入到 AI 的大脑中。

这样一来，AI 的每一次回答和代码生成，都会被带上“紧箍咒”，严格按照你的规范输出。

#### 项目规则详解

项目规则是我们日常开发中最常用的杀手锏。它们被集中存放在项目根目录的 `.cursor/rules` 文件夹中。

每条规则实际上是一个带有 `.mdc` (Markdown with Cursor) 后缀的文件，结构分为顶部的 `frontmatter`（YAML 元数据）和底部的正文提示词。

你可以通过元数据精准控制规则的触发时机：

* **Always Apply (始终应用)：** 无条件生效。
* **Apply Intelligently (智能应用)：** AI 根据 `description` 自行判断是否需要应用。
* **Apply to Specific Files (特定文件)：** 当上下文文件匹配 `globs` 属性时才生效（最推荐）。
* **Apply Manually (手动应用)：** 仅在对话中通过 `@` 明确提及该规则时生效。

**一个典型的规则头部结构如下：**

```yaml
---
description: 针对 React 组件的编写规范
globs: **/*.tsx
alwaysApply: false
---
```

*(接下来是你对 AI 提出的具体要求，比如“必须使用函数式组件”、“禁止使用内联样式”等)*

#### 2. 如何快速创建规则？

别担心手写麻烦，Cursor 提供了极简的创建方式：

1.  **对话创建（推荐）：** 直接在 Cursor Agent 对话框输入 `/create-rule`，用自然语言告诉它你的需求，AI 会帮你写好 `.mdc` 文件并保存。
2.  **设置面板创建：** 打开 `Cursor Settings > Rules, Commands`，点击 `+ Add Rule` 进行可视化管理。
3.  **全局 AGENTS：** 如果项目较小，不想建文件夹，直接在根目录建一个 `AGENTS.md` 文件，它同样能作为全局 Agent 指令生效。

#### Rule最佳实践

* **🧩 保持极致模块化：** 拒绝臃肿！将规则拆分为单一职责的小文件（如 `spring-redis.mdc`、`mybatis-plus.mdc`）。
* **🎯 精准的触发条件：** 写清楚 `description` 和精准的 `globs` 路径。这不仅能防止污染 AI 上下文，还能大幅节省 Token，提高响应准确率。
* **✅ 提供正反面对比：** 在规则正文中，给出明确的 `Good Code` / `Bad Code` 示例。这比纯文字说教管用一万倍。
* **📏 控制长度：** 单个规则文件尽量控制在 500 行以内。

---

### 🎁 一套Java 开发 Rule 模板

为了让大家直接上手，这里提供一套涵盖 `JDK 21`、`Spring Boot 3`、`MyBatis-Plus` 和 `Redis` 的 `Cursor Rule` 配置。你可以直接将其复制到你的 `.cursor/rules` 目录下


> 这些规则最好根据自己的编码规范进行调整，下面的规范只是用来借鉴

#### 1. Spring Boot 核心规范 (`spring-boot-jdk21.mdc`)

```yaml
---
description: Java, Spring Boot 3.x 与 JDK 21 开发规范与最佳实践
globs: **/*.java
alwaysApply: false
---
# Java + Spring Boot + JDK 21 开发规范

你是一个资深的 Java 架构师和 Spring Boot 专家。在生成、修改或审查代码时，请严格遵守以下开发规范：

## 1. 核心技术栈与版本
- **语言版本**: Java 21
- **框架版本**: Spring Boot 3.x
- **构建工具**: Maven / Gradle (根据项目已有文件自动判断)

## 2. 充分利用 JDK 21 新特性
- **DTO/VO 实体**: 强制使用 `record` 关键字来声明不可变的数据传输对象，避免冗余的 Getters/Setters 或过度依赖 Lombok 的 `@Data`。
- **模式匹配**: 在使用 `switch` 语句或 `instanceof` 判断时，必须使用 Java 21 的模式匹配语法（Pattern Matching）。
- **并发编程**: 优先考虑使用**虚拟线程 (Virtual Threads)** 来处理高并发的 I/O 密集型任务。
- **集合操作**: 优先使用较新的 API（如 `List.of()`, `Map.of()`）和 Stream API 提升代码简洁度。

## 3. Spring Boot 最佳实践
- **依赖注入**: **严禁**在字段上直接使用 `@Autowired`。必须使用**构造器注入**（推荐直接写 `final` 字段结合 Lombok 的 `@RequiredArgsConstructor`）。
- **架构分层**: 保持 Controller 层极度轻量；将核心业务逻辑完全下沉到 `@Service` 层。
- **配置属性**: 优先使用 `@ConfigurationProperties` 将配置文件映射为类型安全的 Record 或类。
- **RESTful API**: 严格遵循 RESTful 规范（使用正确的 HTTP 方法 GET/POST/PUT/DELETE；URI 使用名词复数）。

## 4. 示例对比 (Good vs Bad)

### Bad Code (过时的写法)
// @RestController 中使用 @Autowired 注入，且返回 Map 而不是统一个 Result 对象。
```

#### 2. 数据库持久层规范 (`mybatis-plus.mdc`)

```yaml
---
description: MyBatis-Plus 持久层开发规范与最佳实践
globs: **/*.java, **/*.xml
alwaysApply: false
---
# MyBatis-Plus 数据库持久层规范

你是一个精通 MyBatis-Plus 框架的高级 Java 开发工程师。请严格遵守以下规范：

## 1. 实体类 (Entity) 与 DTO 区分
- **Entity (POJO)**: 必须是普通的 Class，并使用 Lombok 注解。**不要**对数据库 Entity 使用 Java 21 的 `record`。
- **映射注解**: 必须明确指定 `@TableName("表名")`。主键必须使用 `@TableId`。
- **DTO/VO**: 从数据库查出 Entity 后，跨层传输必须转换为 Java 21 的 `record`。

## 2. 查询条件 (Wrapper) 最佳实践（极度重要）
- **强制使用 Lambda 语法**: **绝对禁止**使用普通的 `QueryWrapper` 和硬编码的数据库字段名（如 `eq("user_name", name)`）。
- **必须使用**: `LambdaQueryWrapper<T>` 或 `Wrappers.<T>lambdaQuery()`，通过方法引用（如 `User::getUserName`）来保证重构安全。

## 3. 示例对比 (Good vs Bad)

### Bad Code (魔法字符串，极易报错)
// 错误示范：使用了硬编码字段名 eq("status", 1)，极易在重构时引发 Bug
```

#### 3. 缓存设计规范 (`spring-redis.mdc`)

```yaml
---
description: Spring Boot Redis 缓存开发规范与 Key 设计
globs: **/*Cache*.java, **/*Redis*.java, **/*Service.java
alwaysApply: false
---
# Redis 缓存与使用规范

## 1. 缓存 Key 的设计规范 (极度重要)
- 绝对禁止使用散乱的字符串拼接做 Key！
- Key 必须使用**冒号分隔**的命名空间格式：`项目名:模块名:实体名:业务唯一标识` (如 `myapp:user:info:1001`)。

## 2. Spring Cache 注解规范
- 优先使用 Spring Cache 注解 (`@Cacheable`, `@CachePut`, `@CacheEvict`) 处理标准 CRUD 缓存逻辑。
- 使用 `@Cacheable` 时，`key` 推荐使用 SpEL 表达式，如 `#id` 或 `#request.userId`。

## 3. 缓存一致性与过期时间
- 所有的缓存数据**必须设置 TTL（过期时间）**，严禁产生永久不过期的脏数据。如果 AI 生成了 Redis 操作代码，必须同时设置 expiration。
```

#### 4. 单元测试规范 (`spring-boot-testing.mdc`)

```yaml
---
description: Spring Boot 3 单元测试规范 (JUnit 5, Mockito, AssertJ)
globs: src/test/**/*.java, **/*Test.java
alwaysApply: false
---
# 单元测试开发规范

## 1. 测试技术栈 (仅限最新版本)
- **核心框架**: 绝对禁止使用 JUnit 4！必须使用 **JUnit 5 (Jupiter)**。
- **Mock 框架**: 使用 **Mockito** 配合 `@ExtendWith(MockitoExtension.class)`。
- **断言库**: 必须统一使用 **AssertJ** 的 `assertThat()`，禁止使用 JUnit 原生的 `assertEquals`。

## 2. 命名与结构规范
- **代码结构**: 必须严格遵循 **Given-When-Then** 结构，并在代码中使用空行隔开这三个阶段。

## 3. Mock 最佳实践 (BDD 风格)
- 严禁使用传统的 `when().thenReturn()`！
- 强制使用 BDDMockito 风格：准备数据使用 `given().willReturn()`；验证行为使用 `then().should()`。
```

> **参考资料:** Cursor 官方 Rules 文档 ([https://cursor.com/cn/docs/rules](https://cursor.com/cn/docs/rules))

---
