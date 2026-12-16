"""Run with python -m app.migrate against a pre-created MySQL database."""
import asyncio
from app.api import bigdata, files, exchange
from app.core.db import SessionLocal, engine, execute, fetch_one

VERSION = 3


async def migrate(db):
    lock = await fetch_one(db, "SELECT GET_LOCK(CONCAT(DATABASE(), '-integration-migration'),30) AS acquired")
    if not lock or not lock["acquired"]:
        raise RuntimeError("Another schema migration is in progress")
    try:
        await execute(db, """CREATE TABLE IF NOT EXISTS integration_migrations (
            version INT PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP) ENGINE=InnoDB""")
        current = await fetch_one(db, "SELECT COALESCE(MAX(version),0) AS version FROM integration_migrations")
        if current["version"] >= VERSION:
            return
        if current["version"] < 1:
            await baseline(db)
            await execute(db, "INSERT INTO integration_migrations (version) VALUES (1)")
        if not await fetch_one(db, "SHOW COLUMNS FROM bigdata_upload_owners LIKE 'result_hash'"):
            await execute(db, "ALTER TABLE bigdata_upload_owners ADD COLUMN result_hash VARCHAR(64) NULL")
        await execute(db, """CREATE TABLE IF NOT EXISTS ai_conversations (
            id CHAR(32) PRIMARY KEY, owner_id VARCHAR(80) NOT NULL, workspace CHAR(64) NOT NULL,
            title VARCHAR(100) NOT NULL, revision INT NOT NULL DEFAULT 0,
            updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
            KEY by_owner(owner_id,workspace,updated_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        await execute(db, """CREATE TABLE IF NOT EXISTS ai_turns (
            conversation_id CHAR(32) NOT NULL, seq INT NOT NULL,
            question TEXT NOT NULL, answer MEDIUMTEXT NOT NULL, sources MEDIUMTEXT NOT NULL,
            mode VARCHAR(16) NOT NULL, PRIMARY KEY(conversation_id,seq),
            FOREIGN KEY(conversation_id) REFERENCES ai_conversations(id) ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        await execute(db, """CREATE TABLE IF NOT EXISTS ai_knowledge (
            source_id VARCHAR(180) PRIMARY KEY, title VARCHAR(200) NOT NULL, content TEXT NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
        from app.api.ai import knowledge_chunks
        for item in knowledge_chunks():
            title = item["text"].splitlines()[0].lstrip("# ").strip()[:200]
            if len(item["text"].splitlines()) > 1:
                await execute(db, """INSERT IGNORE INTO ai_knowledge(source_id,title,content)
                    VALUES (?,?,?)""", [item["id"], title, item["text"][:4000]])
        await execute(db, "INSERT INTO integration_migrations (version) VALUES (?)", [VERSION])
    finally:
        await fetch_one(db, "SELECT RELEASE_LOCK(CONCAT(DATABASE(), '-integration-migration'))")


async def baseline(db):
    await execute(db, """CREATE TABLE IF NOT EXISTS integration_users (
        id VARCHAR(36) PRIMARY KEY, account VARCHAR(64) NOT NULL UNIQUE,
        display_name VARCHAR(64) NOT NULL,password_salt VARCHAR(64) NOT NULL,
        password_hash VARCHAR(255) NOT NULL,app_rule_list VARCHAR(255) NOT NULL,
        status TINYINT NOT NULL DEFAULT 1,created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    await execute(db, """CREATE TABLE IF NOT EXISTS `pay_table` (
  `id` CHAR(36) NOT NULL COMMENT '订单ID(UUID)',
  `user_from` VARCHAR(64) NOT NULL COMMENT '下单账号',
  `pay_type` ENUM('buy', 'sell') NOT NULL COMMENT '交易类型:买/卖',
  `to_type` VARCHAR(16) NOT NULL COMMENT '支付币种',
  `to_value` DECIMAL(20,8) NOT NULL COMMENT '支付数量',
  `get_type` VARCHAR(16) NOT NULL COMMENT '到账币种',
  `get_value` DECIMAL(20,8) NOT NULL COMMENT '到账数量',
  `pay_from` VARCHAR(32) DEFAULT NULL COMMENT '支付渠道:zfb/wx',
  `pay_with` VARCHAR(64) DEFAULT NULL COMMENT '支付通道说明',
  `status` ENUM('created', 'pending', 'cancel', 'success') NOT NULL DEFAULT 'created' COMMENT '订单状态',
  `create_time` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `end_time` DATETIME DEFAULT NULL COMMENT '完成/取消时间',
  PRIMARY KEY (`id`),
  KEY `idx_pay_table_user_from` (`user_from`),
  KEY `idx_pay_table_status` (`status`),
  KEY `idx_pay_table_create_time` (`create_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='快捷买币订单表'""")
    await execute(db, """CREATE TABLE IF NOT EXISTS bigdata_user_init (
        user_id VARCHAR(80) PRIMARY KEY, initialized_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    await bigdata.initialize_bigdata_schema(db)
    await files.ensure_file_owner_schema(db)
    await exchange.ensure_market_schema(db)
    await exchange.ensure_demo_schema(db)


async def main():
    try:
        async with SessionLocal() as db:
            await migrate(db)
        print(f"Schema is ready (v{VERSION})")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
