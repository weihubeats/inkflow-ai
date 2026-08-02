## 漏洞概述

近日，安全社区披露了针对 **Fastjson 1.2.83 及以下版本** 的新机制绕过手法。

与以往依赖第三方 `gadget` 类（如 `JdbcRowSetImpl`）的利用方式不同

该漏洞利用 Fastjson 内部对 `@JSONType` 注解的资源探测机制，结合现代 Java 应用（如 Spring Boot）的类加载器特质，实现了**无 Gadget 依赖、默认配置下（无需开启 autoTypeSupport）的远程代码执行（RCE）**。



| 维度         | 信息                                                         |
| ------------ | ------------------------------------------------------------ |
| **漏洞类型** | 远程代码执行（RCE）                                          |
| **影响版本** | Fastjson $\le$ 1.2.83                                        |
| **利用前提** | 默认配置（未开启 SafeMode，使用支持 URL/Jar 协议加载的 ClassLoader） |
| **利用门槛** | 低（无需目标存在特定第三方 Gadget 库）                       |

---

## 漏洞成因与原理剖析

### 1. 核心成因：逻辑顺序越权

在 `Fastjson` 的 `checkAutoType` 校验流程中

为了判断传入的类是否带有 `@JSONType` 注解

代码会在进行白名单/黑名单校验前，优先尝试通过 `ClassLoader` 去探测并加载相关的类资源。

> **关键缺陷**：这一“探测行为”发生在 **AutoType 安全检查生效之前**。攻击者利用这一点，巧妙的跳过了 `AutoType` 的黑白名单机制

### 2. 攻击链条解析

```
传入恶意 JSON 负载
   │
   ▼
触发 Fastjson 内部 checkAutoType 处理
   │
   ▼
进入 @JSONType 资源探测分支（跳过 AutoType 规则检查）
   │
   ▼
调用 LaunchedURLClassLoader / 关联类加载器解析资源路径
   │
   ▼
向远程服务器请求拉取恶意 JAR/Class 资源
   │
   ▼
触发类的定义与静态初始化代码块 <clinit> 执行 ──► 达成 RCE
```

## 影响范围与风险评估


* **受影响版本**：Fastjson $\le$ 1.2.83

* **安全风险**：
  * **完全控制服务器**：攻击者能够以运行 Java 进程的权限执行任意系统命令
  
  * **横向移动与数据泄露**：可能导致内网被进一步渗透、核心数据库与业务数据泄露。

---

## 修复与防护方案


针对该漏洞，建议采取“**短期应急拦截 + 长期架构升级**”的组合防御策略：

###  临时缓解方案

#### 1. 开启 SafeMode（推荐措施）

SafeMode（安全模式）将彻底禁用包含 `@type` 字段的 JSON 解析，从根源上阻断所有基于 `AutoType` 机制的攻击

* **代码配置**：

  ```java
  ParserConfig.getGlobalInstance().setSafeMode(true);
  ```

* **JVM 启动参数**：

  ```bash
  -Dfastjson.parser.safeMode=true
  ```

#### 2. 切换至 `noneautotype` 版本

Fastjson 官方推出了剥离 AutoType 功能的独立依赖，可直接通过 Maven 进行替换：

```xml
<dependency>
    <groupId>com.alibaba</groupId>
    <content>fastjson</content>
    <version>1.2.83_noneautotype</version>
</dependency>
```

#### 3. WAF / 网关策略拦截

在入口网关（Nginx、WAF 等）配置检测规则，针对请求体（Body）和请求参数（URL Query）中包含 `"@type"` 关键字的 `JSON` 数据进行拦截。

> **注意**：需关注编码绕过（如 Unicode 编码、转义字符等），避免被攻击者利用编码变形绕过规则

---

### 二、 长期根治方案

#### 1. 升级至 Fastjson2 (推荐)

 Fastjson 1.x 架构由于历史包袱较重，防护逻辑多依赖黑白名单与补丁修复
 
建议将项目升级至 **Fastjson 2.x**（`com.alibaba.fastjson2`）

2.x 架构重构了类型解析与反序列化逻辑，默认安全性显著提升

#### 2. 迁移至 Jackson

对于新项目或有重构计划的系统，可以考虑切换至 Spring Boot 默认集成的 **Jackson**，减少因特定库历史机制带来的反序列化安全风险

---

## 总结与安全建议

本次 Fastjson 1.2.83 问题的暴露再次提醒我们：**反序列化漏洞的根本解决不能仅依赖黑白名单的修修补补。**

在日常开发与运维中：

1. **保持依赖更新**：建立软组件（SCA）自动化扫描机制，及时感知高危依赖。
2. **默认安全（Secure by Default）**：对不再需要反序列化复杂类型的应用，默认开启 SafeMode

3. **最小权限运行**：生产环境中 Java 容器应用应尽量避免使用 root 权限运行，降低 RCE 后的实际破坏程度。

---

