## 大多数开发者存储金钱时的隐藏 Bug
想象一下，你正在为一个价值百万美元的金融科技应用构建后端。你在数据库中用单个数字存储每个用户的余额。这感觉很简单：资金流动时，只需更新这个数字。
但只需一行代码，比如 `UPDATE accounts SET balance = balance - 100`，你就创建了一个可能静默损失数百万的系统。服务器崩溃、竞态条件或精心设计的攻击，都可能导致资金凭空消失或凭空出现。
没有审计追踪，无法知道发生了什么，也无法证明这不是故意发生的。
这不仅仅是理论上的风险。即使是经验丰富的开发者也会掉进这个陷阱。世界上最受信任的金融系统通过使用**复式记账法**来避免这个问题。每笔交易都会创建两条记录：一个账户的借方，另一个账户的贷方。这让你可以从历史记录中重建每一分钱，发现不一致之处，并审计每笔交易。
没有删除操作，也没有静默更新。只有一条**仅追加的追踪记录**，让欺诈和 Bug 更难隐藏。
在本指南中，你将使用受真实金融科技公司启发的模式，用 Go 和 PostgreSQL 构建一个健壮的后端。你将学习如何设计复式账本，使用 `sqlc` 生成类型安全的 SQL，以及编写即使在重负载下也安全的交易。
到结束时，你将理解为什么这些模式很重要——以及如何利用它们构建可以信任处理真实金钱的软件。
## 项目资源
项目仓库：https://github.com/PaulBabatuyi/double-entry-bank-Go
前端仓库：https://github.com/PaulBabatuyi/double-entry-bank
在线前端：https://golangbank.app
在线 Swagger 后端 API：https://golangbank.app/swagger
## 前置条件和项目概述
在开始之前，请确保安装了以下内容：
- Go 1.23 或更新版本
- Docker 和 Docker Compose
- `golang-migrate` CLI：`go install github.com/golang-migrate/migrate/v4/cmd/migrate@latest`
- `sqlc` CLI：`go install github.com/sqlc-dev/sqlc/cmd/sqlc@latest`
你还需要对 PostgreSQL 和 REST API 有基本了解才能跟上。
如果你之前构建过 CRUD 应用，你就已经准备好了。该项目使用 `sqlc` 进行类型安全查询，使用 JWT 进行身份验证，并采用分层架构，将业务逻辑、持久化和 HTTP 处理清晰地分离。
项目结构如下：
```
.
├── cmd/                # 服务器入口点
│   └── main.go
├── internal/
│   ├── api/            # HTTP 处理器和中间件
│   ├── db/             # 存储层（交易、sqlc）
│   └── service/        # 业务逻辑（账本操作）
├── postgres/
│   ├── migrations/     # SQL 迁移文件
│   └── queries/        # sqlc 查询文件
├── docs/               # Swagger 文档
├── Dockerfile, docker-compose.yml, Makefile
└── README.md
```
架构遵循清晰的三层模式：
- **API 层**：处理 HTTP 请求、身份验证和路由。
- **服务层**：包含业务逻辑。这是执行复式记账规则的地方。
- **存储层**：管理数据库交易和持久化。
每个请求都从处理器流向服务层，再到存储层，最后到 PostgreSQL。这种分离使代码更易于测试、调试和扩展。
## 后端请求流程
```
graph TD
    A[HTTP 请求] --> B[处理器 - API 层]
    B --> C[LedgerService - 业务逻辑]
    C --> D[存储 - 持久化层]
    D --> E[(PostgreSQL)]
    E --> D
    D --> C
    C --> B
    B --> F[HTTP 响应]
```
## 复式记账基础：如何追踪每一分钱
让我们深入了解使这个系统坚不可摧的核心：**复式记账法**。每个操作——存款、取款或转账——都会创建两条始终平衡的条目。这是银行、支付应用甚至加密货币交易所不会丢失资金追踪的秘密武器。
想象一个简单的 1000 美元存款：
| 账户 | 借方 | 贷方 |
|------|------|------|
| 用户账户 | | 1,000 |
| 结算账户 | 1,000 | |
**总借方始终等于总贷方**。这是基本规则。系统中的每个操作都产生完全相同的结构，没有例外。
现在想象从用户 A 到用户 B 的 200 美元转账。注意这里有四条条目，而不是两条——两个账户的两侧都被记录：
| 账户 | 借方 | 贷方 | 描述 |
|------|------|------|------|
| 用户 A | 200 | | 转账给用户 B |
| 用户 B | | 200 | 从用户 A 转账 |
两条条目共享相同的 `transaction_id`，因此你可以随时通过单个查询检索发生的完整情况。没有猜测，没有重建，账本讲述完整的故事。
## 为什么结算账户会变成负数
这会让新手困惑，所以值得明确解释。当用户存入 1000 美元时，结算账户被借记 1000 美元。经过多次用户存款后，结算余额将为负数。这是正确且预期的：它代表系统当前代表用户持有的真实世界资金总额。不变式是：
```
SUM(所有用户账户余额) + 结算余额 = 0
```
如果这不成立，说明出了问题。
## 在数据库中强制执行规则
数据库本身强制执行这些规则，而不仅仅是应用程序代码。以下是 `entries` 表迁移的核心：
```sql
CREATE TABLE IF NOT EXISTS entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    debit NUMERIC(19,4) NOT NULL DEFAULT 0.0000 CHECK (debit >= 0),
    credit NUMERIC(19,4) NOT NULL DEFAULT 0.0000 CHECK (credit >= 0),
    transaction_id UUID NOT NULL,
    operation_type operation_type NOT NULL,
    description TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT check_single_side CHECK (
        (debit > 0 AND credit = 0) OR (debit = 0 AND credit > 0)
    )
);
```
让我们分解每个部分的重要性：
- **单侧条目是不可能的**。`check_single_side` 约束意味着每个条目必须是借方或贷方，不能同时是两者。如果你尝试插入无效行，数据库会拒绝它——没有绕过的方法。
- **每个交易都被链接**。借方和贷方条目共享相同的 `transaction_id`（一个 UUID）。这让你可以立即获取任何操作的两侧，使审计和调试变得简单。
- **操作类型是明确的**。`operation_type` 列是数据库级别的枚举，因此只允许有效的类型，如 `deposit`、`withdrawal` 或 `transfer`。没有拼写错误，没有意外。
## 结算账户：系统的锚点
每个真实世界的账本都需要一种方式来表示进入或离开系统的资金。这就是结算账户的作用。以下是它在数据库中的初始化方式：
```sql
INSERT INTO accounts (id, name, balance, currency, is_system)
SELECT gen_random_uuid(), 'Settlement Account', 0.0000, 'USD', TRUE
WHERE NOT EXISTS (
    SELECT 1 FROM accounts WHERE is_system = TRUE AND name = 'Settlement Account'
);
```
结算账户代表"外部世界"。当用户存入资金时，它来自结算账户。当他们取款时，资金返回。使用 `WHERE NOT EXISTS` 使这个迁移具有幂等性——也就是说，可以多次运行而不会创建重复项。
## 使用 sqlc 进行类型安全 SQL：不再有意外
在金融系统中，你无法承受数据库层带来的意外。这就是为什么该项目使用 `sqlc`，一个在编译时将你的 SQL 查询转换为类型安全 Go 代码的工具。
使用 `sqlc`，你可以确切地看到运行了什么 SQL，在生产环境之前捕获错误，并避免大多数 ORM 的"魔法"（和隐藏 Bug）。每个查询都是明确的，每个类型都被检查，你获得了两全其美：原始 SQL 的强大功能和 Go 的安全性。
## 为什么 NUMERIC 变成 String（而不是 float64）
这是 `sqlc.yaml` 中一个微妙但关键的细节：
```yaml
overrides:
    - db_type: "pg_catalog.numeric"
      go_type: "string"
    - column: "entries.debit"
      go_type: "string"
    - column: "entries.credit"
      go_type: "string"
    - column: "accounts.balance"
      go_type: "string"
    - db_type: "operation_type"
      go_type: "string"
```
为什么是 `string`，而不是 `float64`？浮点运算不精确。在大多数编程语言中，`0.1 + 0.2` 不等于精确的 `0.3`。
对于金钱，你需要精确的十进制运算。该项目使用 `shopspring/decimal` 进行所有计算，并将金额存储为字符串，在服务层边界进行转换。数据库列本身是 `NUMERIC(19,4)`，存储精确的十进制数——没有浮点舍入会触及你的资金。
## 防止竞态条件：使用 FOR UPDATE 锁定
系统中最重要的查询之一是 `GetAccountForUpdate`：
```sql
SELECT * FROM accounts
WHERE id = $1
LIMIT 1
FOR UPDATE; -- 锁定行以进行更新，防止 TOCTOU 竞态
```
这个查询使用 `FOR UPDATE` 在交易期间锁定账户行。为什么？想象两个请求都看到 500 美元余额，都尝试提取 400 美元。没有锁定，两个都会成功，最终余额为负数。使用 `FOR UPDATE`，第二个交易等待第一个完成，消除了这种经典的竞态条件。
## 计算真实余额：始终信任条目
任何账户的真实来源是其条目的总和，而不是非规范化的余额列。以下是对账查询：
```sql
SELECT CAST(
    (COALESCE(SUM(credit), 0::NUMERIC) - COALESCE(SUM(debit), 0::NUMERIC))
    AS NUMERIC(19,4)
) AS calculated_balance
FROM entries
WHERE account_id = $1;
```
这从账本本身计算真实余额。这是你捕获 Bug、审计系统并证明每一分钱都被追踪的方式。`accounts` 上的余额列是用于快速读取的非规范化缓存——而这个查询是验证它的真实来源。
## 存储层：交易和自动重试
系统中的每个金融操作都在交易内部运行——没有例外。这是由存储层中的 `ExecTx` 模式强制执行的：
```go
func (store *Store) ExecTx(ctx context.Context, fn func(q *sqlc.Queries) error) error {
    const maxAttempts = 10
    var lastErr error
    for attempt := 0; attempt < maxAttempts; attempt++ {
        lastErr = store.execTxOnce(ctx, fn)
        if lastErr == nil {
            return nil
        }
        if !isSerializationError(lastErr) {
            return lastErr
        }
        if attempt < maxAttempts-1 {
            if waitErr := sleepWithContext(ctx, retryWait(attempt)); waitErr != nil {
                return waitErr
            }
        }
    }
    return fmt.Errorf("transaction failed after %d attempts due to serialization conflicts: %w", maxAttempts, lastErr)
}
```
### 为什么使用可序列化隔离？
交易使用 PostgreSQL 最严格的隔离级别：`sql.LevelSerializable`。这就像一次运行一个交易，消除了整类并发 Bug。如果两个操作会冲突，PostgreSQL 会中止一个并返回序列化错误（SQLSTATE 40001）。
### 自动重试：处理真实世界的并发
当发生序列化错误时，代码会自动使用指数退避重试：
```go
func retryWait(attempt int) time.Duration {
    base := 50 * time.Millisecond
    for i := 0; i < attempt; i++ {
        base *= 2
        if base >= time.Second {
            return time.Second
        }
    }
    return base
}
func sleepWithContext(ctx context.Context, d time.Duration) error {
    select {
    case <-ctx.Done():
        return ctx.Err()
    case <-time.After(d):
        return nil
    }
}
```
退避从 50ms 开始，每次尝试翻倍，上限为 1 秒。最多尝试 10 次。如果客户端在重试期间断开连接，`sleepWithContext` 会检测到取消的上下文并立即返回。这意味着没有浪费资源。
## 服务层：业务逻辑与复式记账的交汇点
服务层是系统的核心。它的工作是将业务操作——存款、取款、转账——转换为始终平衡的复式日记账条目。
### 存款：给用户账户贷记，给结算账户借记
每个存款创建两条条目：给用户账户的贷记和给结算账户的匹配借记。两条条目共享相同的交易 ID。
```go
func (s *LedgerService) Deposit(ctx context.Context, accountID uuid.UUID, amountStr string) error {
    amount, err := validatePositiveAmount(amountStr)
    if err != nil {
        return err
    }
    return s.store.ExecTx(ctx, func(q *sqlc.Queries) error {
        settlement, err := q.GetSettlementAccountForUpdate(ctx)
        if err != nil {
            return fmt.Errorf("settlement account not found: %w", err)
        }
        account, err := q.GetAccountForUpdate(ctx, accountID)
        if err != nil {
            return fmt.Errorf("account not found: %w", err)
        }
        if account.Currency != settlement.Currency {
            return ErrCurrencyMismatch
        }
        txID := uuid.New()
        // 1. 给用户账户贷记
        _, err = q.CreateEntry(ctx, sqlc.CreateEntryParams{
            AccountID:     accountID,
            Debit:         decimal.Zero.StringFixed(4),
            Credit:        amount.StringFixed(4),
            TransactionID: txID,
            OperationType: "deposit",
            Description:   sql.NullString{String: "External deposit", Valid: true},
        })
        if err != nil { return err }
        // 2. 给结算账户借记（对应条目）
        _, err = q.CreateEntry(ctx, sqlc.CreateEntryParams{
            AccountID:     settlement.ID,
            Debit:         amount.StringFixed(4),
            Credit:        decimal.Zero.StringFixed(4),
            TransactionID: txID,
            OperationType: "deposit",
            Description:   sql.NullString{String: fmt.Sprintf("Deposit to account %s", accountID), Valid: true},
        })
        if err != nil { return err }
        // 3. 原子更新两个余额
        if err = q.UpdateAccountBalance(ctx, sqlc.UpdateAccountBalanceParams{
            Balance: amount.StringFixed(4), ID: accountID,
        }); err != nil { return err }
        return q.UpdateAccountBalance(ctx, sqlc.UpdateAccountBalanceParams{
            Balance: amount.Neg().StringFixed(4), ID: settlement.ID,
        })
    })
}
```
有两点值得强调。首先，在写入任何条目之前，两个账户都使用 `GetAccountForUpdate` 和 `GetSettlementAccountForUpdate` 锁定。这防止任何其他并发交易读取过时的余额并基于它操作。
其次，使用 `amount.Neg()` 给结算账户借记。它的余额下降，代表现在在系统内部持有的真实资金。
### 取款：给用户账户借记，给结算账户贷记
取款是存款的镜像。关键区别是资金不足检查，必须在获得锁定后在交易内部进行：
```go
balanceDec, err := decimal.NewFromString(account.Balance)
if err != nil {
    return errors.New("invalid balance")
}
if balanceDec.LessThan(amount) {
    return ErrInsufficientFunds
}
```
在 `FOR UPDATE` 之后在交易内部检查余额至关重要。在交易外部、之前检查会创建经典的检查到使用时间（TOCTOU）竞态。两个并发取款都可能通过检查，然后都执行，透支账户。
500 美元取款的条目如下：
| 账户 | 借方 | 贷方 |
|------|------|------|
| 用户账户 | 500 | |
| 结算账户 | | 500 |
结算账户被贷记，因为真实资金正在离开系统，并"返回"到外部世界。
### 转账：用户到用户，不涉及结算
转账直接在两个用户账户之间移动资金。结算账户不参与。两个账户都被锁定，货币被验证，在创建任何条目之前运行资金不足检查：
```go
func (s *LedgerService) Transfer(ctx context.Context, fromID, toID uuid.UUID, amountStr string) error {
    amount, err := validatePositiveAmount(amountStr)
    if err != nil { return err }
    if fromID == toID {
        return ErrSameAccountTransfer
    }
    return s.store.ExecTx(ctx, func(q *sqlc.Queries) error {
        fromAcc, err := q.GetAccountForUpdate(ctx, fromID)
        if err != nil { return err }
        toAcc, err := q.GetAccountForUpdate(ctx, toID)
        if err != nil { return err }
        if fromAcc.Currency != toAcc.Currency {
            return ErrCurrencyMismatch
        }
        fromBalance, _ := decimal.NewFromString(fromAcc.Balance)
        if fromBalance.LessThan(amount) {
            return ErrInsufficientFunds
        }
        txID := uuid.New()
        // 借记发送方，贷记接收方——相同的交易 ID
        // ... CreateEntry 调用 + UpdateAccountBalance 调用
    })
}
```
200 美元转账在相同的 `transaction_id` 下创建恰好两条条目：
| 账户 | 借方 | 贷方 |
|------|------|------|
| 发送方 | 200 | |
| 接收方 | | 200 |
### 对账账户：信任，但要验证
对账是你证明系统正确性的方式。`ReconcileAccount` 函数比较存储的余额列与 `entries` 表中所有贷方减去借方的总和：
```go
func (s *LedgerService) ReconcileAccount(ctx context.Context, accountID uuid.UUID) (bool, error) {
    account, err := s.store.GetAccount(ctx, accountID)
    if err != nil { return false, fmt.Errorf("account not found: %w", err) }
    calculatedStr, err := s.store.GetAccountBalance(ctx, accountID)
    if err != nil { return false, fmt.Errorf("failed to calculate balance: %w", err) }
    calculated, _ := decimal.NewFromString(calculatedStr)
    stored, _ := decimal.NewFromString(account.Balance)
    if !stored.Equal(calculated) {
        log.Error().
            Str("stored_balance", account.Balance).
            Str("calculated", calculated.StringFixed(4)).
            Msg("Balance mismatch detected")
        return false, fmt.Errorf("balance mismatch: stored %s, calculated %s",
            account.Balance, calculated.StringFixed(4))
    }
    return true, nil
}
```
如果不匹配，说明出了问题：Bug、直接数据库修改或溜过的竞态条件。在生产环境中，这个检查可以作为后台作业运行，在问题成为事件之前捕获它们。
## API 层：安全、可预测和无聊（按设计）
API 层是你的业务逻辑与外部世界交汇的地方。它的工作是安全、可预测，并且，如果你做对了，有点无聊。
### JWT 身份验证：密钥很重要
身份验证使用 JWT 处理。用于签署令牌的密钥必须至少 32 个字符长（因为较短的密钥不安全，可以被暴力破解）。这在启动时强制执行：
```go
// internal/api/middleware.go
func InitTokenAuth(secret string) error {
    if secret == "" {
        return errors.New("JWT_SECRET environment variable is required")
    }
    if len(secret) < 32 {
        return errors.New("JWT_SECRET must be at least 32 characters")
    }
    TokenAuth = jwtauth.New("HS256", []byte(secret), nil)
    return nil
}
```
如果密钥缺失或太短，服务器将拒绝启动。没有回退，没有默认值：系统大声失败，而不是不安全地运行。
### 处理器模式：解析、授权、验证、调用、响应
每个处理器都遵循相同的配方：提取 JWT 声明，解析账户 ID，获取账户并验证所有权，解码请求体，调用服务，并响应。授权总是在调用服务层之前发生。服务不知道用户，保持业务逻辑清晰和可测试。
```go
// internal/api/handler.go
func (h *Handler) Register(w http.ResponseWriter, r *http.Request) {
    var input struct {
        Email    string `json:"email"`
        Password string `json:"password"`
    }
    if err := json.NewDecoder(r.Body).Decode(&input); err != nil {
        respondError(w, http.StatusBadRequest, "invalid input")
        return
    }
    // ... 哈希密码，创建用户，生成 JWT ...
}
```
### 金额规范化：默认防御性
API 客户端以不同格式发送金额——有时是字符串，有时是数字。规范化逻辑确保所有金额都被安全处理：
```go
// internal/api/amount.go
func normalizeAmountInput(value interface{}) (string, error) {
    switch v := value.(type) {
    case string:
        return strings.TrimSpace(v), nil
    case json.Number:
        return strings.TrimSpace(v.String()), nil
    case float64:
        return strconv.FormatFloat(v, 'f', -1, 64), nil
    default:
        return "", errors.New("amount must be a number or string")
    }
}
```
解码器使用 `dec.UseNumber()`，因此 JSON 数字作为 `json.Number` 而不是 `float64` 到达，保留完整精度。`float64` 情况仅作为安全回退存在。
### 前端部署边界
后端不再提供静态前端文件。前端从自己的仓库 https://github.com/PaulBabatuyi/double-entry-bank 单独部署在 https://golangbank.app。
## 本地运行：你的第一个端到端测试
```bash
git clone https://github.com/PaulBabatuyi/double-entry-bank-Go.git
cd double-entry-bank-Go
cp .env.example .env
# 编辑 .env — 使用以下命令设置 JWT_SECRET：openssl rand -base64 32
make postgres
make migrate-up
make server
```
服务器运行后：
- 前端：https://golangbank.app
- Swagger UI：http://localhost:8080/swagger/index.html（本地开发）或 https://golangbank.app/swagger（生产）
- 健康检查：http://localhost:8080/health
Swagger UI 让你探索每个端点，使用 JWT 令牌授权，并直接在浏览器中测试操作。
## 测试：证明系统有效
测试金融系统是不可协商的，关于正确性的声明需要由代码支持。该项目测试所有三层，每层针对不同类型的故障。
### 服务层：核心金融逻辑
最重要的测试位于 `internal/service/ledger_test.go`。它们针对真实的 PostgreSQL 数据库运行——不是模拟——因为基于模拟的测试可能给出虚假的安全感。真实数据库测试捕获只在生产类环境中出现的问题。
```go
func TestDeposit_Success(t *testing.T) {
    ledger := setupTestLedger(t)
    accountID := createTestAccount(t, ledger, "0.00")
    err := ledger.Deposit(context.Background(), accountID, "100.00")
    require.NoError(t, err)
    balance := getAccountBalance(t, ledger, accountID)
    assert.Equal(t, "100.0000", balance)
}
func TestWithdraw_InsufficientFunds(t *testing.T) {
    ledger := setupTestLedger(t)
    accountID := createTestAccount(t, ledger, "50.00")
    err := ledger.Withdraw(context.Background(), accountID, "100.00")
    assert.ErrorIs(t, err, ErrInsufficientFunds)
}
```
`createTestAccount` 辅助函数自动使用结算账户的货币，这很重要：所有账户必须共享货币才能进行转账，使用不同货币的测试会以令人困惑的方式失败。
### 并发测试：证明可序列化隔离有效
这是套件中最重要的测试：
```go
func TestConcurrentDeposits(t *testing.T) {
    ledger := setupTestLedger(t)
    accountID := createTestAccount(t, ledger, "0.00")
    var wg sync.WaitGroup
    wg.Add(2)
    go func() {
        defer wg.Done()
        _ = ledger.Deposit(context.Background(), accountID, "100.00")
    }()
    go func() {
        defer wg.Done()
        _ = ledger.Deposit(context.Background(), accountID, "100.00")
    }()
    wg.Wait()
    balance := getAccountBalance(t, ledger, accountID)
    assert.Equal(t, "200.0000", balance)
}
```
两个 goroutine 同时存款。可序列化隔离级别和重试逻辑确保两个操作都成功，并且没有一个覆盖另一个。没有 `FOR UPDATE` 锁定和交易重试逻辑，这个测试会以非确定性方式失败——这正是那种在开发中无法重现但在生产中灾难性的 Bug。
### 存储层：交易机制
`internal/db/store_test.go` 中的测试验证重试基础设施本身，不需要数据库连接：
```go
func TestIsSerializationError(t *testing.T) {
    pqErr := &pq.Error{Code: "40001"}
    assert.True(t, isSerializationError(pqErr))
    assert.False(t, isSerializationError(errors.New("some other error")))
}
func TestRetryWait(t *testing.T) {
    assert.Equal(t, 50*time.Millisecond, retryWait(0))
    assert.Equal(t, 100*time.Millisecond, retryWait(1))
    assert.Equal(t, 200*time.Millisecond, retryWait(2))
    assert.Equal(t, time.Second, retryWait(5)) // 上限
}
func TestSleepWithContext_Cancel(t *testing.T) {
    ctx, cancel := context.WithCancel(context.Background())
    cancel() // 立即取消
    err := sleepWithContext(ctx, 50*time.Millisecond)
    assert.Error(t, err) // 应该立即返回，不等待
}
```
### API 层：身份验证和输入处理
`internal/api/handler_test.go` 中的处理器测试验证 HTTP 层在其边界处行为正确：
```go
func TestRegisterHandler_BadRequest(t *testing.T) {
    h := setupTestHandler(t)
    req := httptest.NewRequest(http.MethodPost, "/register", nil)
    rw := httptest.NewRecorder()
    h.Register(rw, req)
    assert.Equal(t, http.StatusBadRequest, rw.Code)
}
func TestRegisterHandler_Success(t *testing.T) {
    h := setupTestHandler(t)
    _ = InitTokenAuth("fV7sliKV3qn657I60wEFtw/Auk/0bNU9zdp30wFzfDg=")
    email := "testuser_" + uuid.New().String() + "@example.com"
    body, _ := json.Marshal(map[string]string{"email": email, "password": "testpassword123"})
    req := httptest.NewRequest(http.MethodPost, "/register", bytes.NewReader(body))
    rw := httptest.NewRecorder()
    h.Register(rw, req)
    assert.Equal(t, http.StatusCreated, rw.Code)
}
```
在电子邮件中使用 `uuid.New().String()` 确保每次测试运行创建唯一用户，防止在相同数据库上重复运行时发生冲突。
中间件测试验证安全边界本身：
```go
func TestInitTokenAuthFromEnv_MissingSecret(t *testing.T) {
    os.Unsetenv("JWT_SECRET")
    err := InitTokenAuthFromEnv()
    assert.Error(t, err) // 没有密钥时必须失败
}
```
### 运行测试
```bash
# 启动数据库
make postgres
# 使用竞态检测运行所有测试
make test
# 使用覆盖率报告运行
make coverage
# 以与 CI 相同的方式运行测试（包括迁移）
make ci-test
```
`-race` 标志对于金融代码是不可协商的。它在运行时检测数据竞态——静态分析无法捕获的东西。如果存在竞态，竞态检测器会发现它。
## 部署：生产中重要的工程决策
该项目的部署设置反映了几个值得理解的工程决策，无论你部署到什么平台。
### 容器启动时的迁移
Docker 入口点在启动 Go 二进制文件之前运行 `golang-migrate up`：
```bash
# docker-entrypoint
migrate -path /app/postgres/migrations -database "$migrate_db_url" up
exec /usr/local/bin/ledger
```
在启动时运行迁移而不是作为单独的 CI 步骤有取舍。好处是简单性：容器启动时总是自洽的。缺点是每次部署稍微长一点。对于个人项目或小团队，这是正确的选择。在大规模时，你会将迁移与部署分离。
### 启动重试逻辑
入口点最多重试迁移 12 次，每次尝试之间睡眠 5 秒：
```bash
max_attempts=12
attempt=1
while [ "$attempt" -le "$max_attempts" ]; do
    migration_output=$(migrate ... up 2>&1)
    # 如果"connection refused"或"timeout"，继续重试
    # 如果任何其他错误，立即失败
    attempt=$((attempt + 1))
done
```
关键的区分是哪些错误触发重试。网络瞬态错误（connection refused、timeout）会重试。其他所有错误——坏的迁移 SQL、缺失的表——立即失败。这避免了当部署有真正问题时等待完整的 60 秒。
### 数据库 URL 回退链
在云环境中，内部数据库 URL 通常是你本地配置的不同变量。`resolveDBURL` 函数透明地处理这个：
```go
func resolveDBURL() string {
    connStr := strings.TrimSpace(os.Getenv("DB_URL"))
    fallbackVars := []string{"INTERNAL_DATABASE_URL", "RENDER_DATABASE_URL", "DATABASE_URL"}
    // 如果 DB_URL 为空或解析为 localhost，则通过链回退
    ...
}
```
这个模式意味着本地开发者在 `.env` 中设置 `DB_URL`，不需要思考它，而部署的容器自动使用内部数据库连接，无需任何手动接线。
### HTTP 服务器超时
服务器配置了明确的超时：
```go
srv := &http.Server{
    Addr:              ":" + port,
    Handler:           r,
    ReadTimeout:       15 * time.Second,
    WriteTimeout:      15 * time.Second,
    IdleTimeout:       60 * time.Second,
    ReadHeaderTimeout: 5 * time.Second,
}
```
没有超时，慢速或恶意的客户端可以无限期地保持连接打开，最终耗尽服务器资源。`ReadHeaderTimeout` 特别重要：它限制服务器在关闭连接之前等待 HTTP 标头的时间，防止 Slowloris 式攻击。
## 结论：为真实世界构建
你刚刚走过了驱动真实金融科技公司系统的核心模式：
- 具有数据库强制执行约束的复式账本
- 用于追踪外部现金流的结算账户
- 具有指数退避重试的可序列化交易
- 用于验证正确性的对账端点
- 使用 `sqlc` 的类型安全查询
- 防止竞态条件的行级锁定
- 证明并发下正确性的测试
这些不仅仅是 Go 模式。它们是 Monzo、Stripe 和 Nubank 等公司使用的相同原则。实现细节不同，但底层想法相同：每一美元都被追踪，每个操作都是原子的，系统总是能解释每一分钱去了哪里。
接下来是什么？三个具体的下一步：
- 添加幂等键以防止重试时的重复交易。如果客户端因为网络超时而重试存款，你需要检测并拒绝重复。
- 添加 Prometheus 指标用于交易延迟和失败率。你想在用户之前知道你的 p99 延迟飙升。
- 添加计划对账作业，按计划为每个账户运行 `ReconcileAccount` 并在不匹配时告警。自动捕获 Bug，在它们成为客户投诉之前。
将余额存储为单个数字并直接更新它的开发者最终会有事件。构建账本的开发者有审计追踪、对账工具，以及一个能解释每一分钱的系统。
这就是金融科技公司工程师这样构建的真正原因：不是因为更复杂，而是因为对金钱实际上是什么更诚实。
![配图](./images/job_30/img_001.svg)
![配图](./images/job_30/img_002.jpeg)
![配图](./images/job_30/img_003.png)
![配图](./images/job_30/img_004.png)
![配图](./images/job_30/img_005.png)
![配图](./images/job_30/img_006.svg)
![配图](./images/job_30/img_007.svg)

本文由「小奏技术」整理转发，仅供技术学习参考。