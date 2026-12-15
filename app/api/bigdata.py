import aiofiles
import copy
import hashlib
import json
import random
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ConfigDict, ValidationError
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import request_data
from app.config import settings
from app.core.auth import auth_dependency
from app.core.db import atomic_write, execute, fetch_all, fetch_one, get_db


bigdata_auth = auth_dependency("bigdata")
router = APIRouter()
NO_DATA = object()


async def initialize_bigdata_schema(db: AsyncSession):
    statements = [
        """CREATE TABLE IF NOT EXISTS ai_property_table (
            id VARCHAR(80) PRIMARY KEY,owner_id VARCHAR(80) NOT NULL DEFAULT 'system',
            cname VARCHAR(255),ename VARCHAR(255),type VARCHAR(100),level INT,
            tags TEXT,department_ename VARCHAR(255),update_time DATETIME,create_time DATETIME,remark TEXT,
            status VARCHAR(50),input_price INT DEFAULT 0,output_price INT DEFAULT 0,context_length INT DEFAULT 0
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS physical_assets (
            id VARCHAR(80) PRIMARY KEY,owner_id VARCHAR(80) NOT NULL DEFAULT 'system',
            name VARCHAR(255),category VARCHAR(100),brand VARCHAR(100),model VARCHAR(100),
            serial_number VARCHAR(255),remark TEXT,img TEXT,purchase_date DATE,purchase_price DOUBLE DEFAULT 0,
            created_at DATETIME,updated_at DATETIME
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS crypto_assets (
            id VARCHAR(80) PRIMARY KEY,symbol VARCHAR(40),name VARCHAR(255),chain VARCHAR(100),type VARCHAR(40),
            contract_address VARCHAR(255),decimals INT DEFAULT 0,current_price DOUBLE DEFAULT 0,
            price_change_24h DOUBLE DEFAULT 0,market_cap DECIMAL(30,2) NOT NULL DEFAULT 0,
            volume_24h DECIMAL(30,2) NOT NULL DEFAULT 0,circulating_supply DECIMAL(30,4) NOT NULL DEFAULT 0,
            total_supply DECIMAL(30,4) NOT NULL DEFAULT 0,all_time_high DOUBLE NOT NULL DEFAULT 0,
            all_time_low DOUBLE NOT NULL DEFAULT 0,is_favorite TINYINT NOT NULL DEFAULT 0,
            owner_id VARCHAR(80) NOT NULL DEFAULT 'system',status VARCHAR(50),created_at DATETIME,updated_at DATETIME,
            UNIQUE KEY uk_bigdata_crypto_owner_symbol (owner_id,symbol)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_assets (
            id VARCHAR(80) PRIMARY KEY,owner_id VARCHAR(80) NOT NULL DEFAULT 'system',
            name VARCHAR(255),price DOUBLE DEFAULT 0,source VARCHAR(255),
            tags TEXT,type VARCHAR(80),category VARCHAR(120),level INT DEFAULT 3,status VARCHAR(50),
            liable_name VARCHAR(120),description TEXT,create_time DATETIME,update_time DATETIME,
            is_demo TINYINT NOT NULL DEFAULT 0,KEY idx_bigdata_assets_updated (update_time)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS todo_table (
            id VARCHAR(80) PRIMARY KEY,create_at DATETIME,update_at DATETIME,user_id VARCHAR(80),
            title VARCHAR(255),detail TEXT,status VARCHAR(40),level INT DEFAULT 3,
            KEY idx_bigdata_todo_owner (user_id,update_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS sys_msg_table (
            id VARCHAR(80) PRIMARY KEY,user_id VARCHAR(80),title VARCHAR(255),content TEXT,msg_status INT DEFAULT 0,
            create_at DATETIME,update_at DATETIME,KEY idx_bigdata_msg_owner (user_id,create_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        *[
            f"""CREATE TABLE IF NOT EXISTS {table} (
                id VARCHAR(80) PRIMARY KEY,user_id VARCHAR(80),name VARCHAR(255),cname VARCHAR(255),ename VARCHAR(255),
                graph_json LONGTEXT,create_at DATETIME,update_at DATETIME,
                KEY idx_bigdata_model_owner (user_id,update_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            for table in ("flow_chart_table", "org_chart_table")
        ],
        """CREATE TABLE IF NOT EXISTS bigdata_models (
            id VARCHAR(80) PRIMARY KEY,user_id VARCHAR(80) NOT NULL,kind VARCHAR(40) NOT NULL,
            name VARCHAR(255),cname VARCHAR(255),ename VARCHAR(255),graph_json LONGTEXT,
            create_at DATETIME,update_at DATETIME,
            KEY idx_bigdata_models_owner (user_id,kind,update_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_model_seed_users (
            user_id VARCHAR(80) PRIMARY KEY,initialized_at DATETIME NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_model_favorites (
            user_id VARCHAR(80) NOT NULL,model_kind VARCHAR(20) NOT NULL,model_id VARCHAR(80) NOT NULL,
            created_at DATETIME NOT NULL,PRIMARY KEY(user_id,model_kind,model_id),
            KEY idx_bigdata_model_favorite (model_kind,model_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS file_table (
            hash VARCHAR(64) PRIMARY KEY,tus_id VARCHAR(255),name VARCHAR(255),extension VARCHAR(40),
            size BIGINT DEFAULT 0,time DATETIME,KEY idx_bigdata_file_tus (tus_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_file_owners (
            owner_id VARCHAR(80) NOT NULL,file_hash VARCHAR(64) NOT NULL,tus_id VARCHAR(255) NOT NULL,
            created_at DATETIME,PRIMARY KEY(owner_id,file_hash),KEY idx_bigdata_file_owner_tus (tus_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_quality_checks (
            id VARCHAR(80) PRIMARY KEY,user_id VARCHAR(80),name VARCHAR(255),source VARCHAR(255),
            rule VARCHAR(120),score DOUBLE,issues INT,status VARCHAR(40),owner VARCHAR(120),checked_at DATETIME,
            KEY idx_bigdata_quality_owner (user_id,id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS bigdata_alerts (
            id VARCHAR(80) PRIMARY KEY,user_id VARCHAR(80),title VARCHAR(255),detail TEXT,level VARCHAR(20),
            source VARCHAR(120),status VARCHAR(40),created_at DATETIME,updated_at DATETIME,
            KEY idx_bigdata_alert_owner (user_id,created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS chart_daily_user_stats (
            day_index INT PRIMARY KEY,user_count INT DEFAULT 0
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        *[
            f"""CREATE TABLE IF NOT EXISTS {table} (
                id INT AUTO_INCREMENT PRIMARY KEY,{key} VARCHAR(120),value INT DEFAULT 0,sort INT DEFAULT 0
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            for table, key in (
                ("chart_domain_distribution", "domain_key"),
                ("chart_region_stats", "region_key"),
                ("chart_module_usage", "module_key"),
            )
        ],
        """CREATE TABLE IF NOT EXISTS chart_asset_growth (
            asset_key VARCHAR(120),month_index INT,value INT DEFAULT 0,PRIMARY KEY(asset_key,month_index)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS chart_map_point (
            id INT AUTO_INCREMENT PRIMARY KEY,lng DOUBLE,lat DOUBLE,color VARCHAR(20),sort INT DEFAULT 0
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        """CREATE TABLE IF NOT EXISTS chart_map_line (
            id INT AUTO_INCREMENT PRIMARY KEY,from_lng DOUBLE,from_lat DOUBLE,to_lng DOUBLE,to_lat DOUBLE,
            color VARCHAR(20),sort INT DEFAULT 0
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
        *[
            f"""CREATE TABLE IF NOT EXISTS {table} (
                id INT AUTO_INCREMENT PRIMARY KEY,value VARCHAR(40),label VARCHAR(80),sort INT DEFAULT 0
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
            for table in ("ai_status_table", "virtual_status_table", "virtual_type_table", "physical_category_table")
        ],
    ]
    for statement in statements:
        await execute(db, statement)
    for table in ("ai_property_table", "physical_assets", "crypto_assets", "bigdata_assets"):
        existing_columns = await fetch_all(db, f"SHOW COLUMNS FROM {table}")
        if "owner_id" not in {str(item.get("Field")) for item in existing_columns}:
            await execute(
                db,
                f"ALTER TABLE {table} ADD COLUMN owner_id VARCHAR(80) NOT NULL DEFAULT 'system'",
            )
    await execute(db, "ALTER TABLE crypto_assets MODIFY owner_id VARCHAR(80) NOT NULL DEFAULT 'system'")
    await execute(db, "UPDATE crypto_assets SET owner_id='system' WHERE owner_id='0'")
    crypto_indexes = await fetch_all(db, "SHOW INDEX FROM crypto_assets")
    index_names = {str(item.get("Key_name")) for item in crypto_indexes}

    if "uk_bigdata_crypto_owner_symbol" not in index_names:
        await execute(
            db,
            "ALTER TABLE crypto_assets ADD UNIQUE KEY uk_bigdata_crypto_owner_symbol (owner_id,symbol)",
        )
    for legacy_name in ("uk_symbol", "uk_bigdata_crypto_symbol"):
        keys = [x for x in crypto_indexes if x["Key_name"] == legacy_name]
        if len(keys) == 1 and keys[0]["Column_name"] == "symbol" and not keys[0]["Non_unique"]:
            await execute(db, f"ALTER TABLE crypto_assets DROP INDEX {legacy_name}")
    for table in ("ai_property_table", "physical_assets", "crypto_assets"):
        cols = await fetch_all(db, f"SHOW COLUMNS FROM {table}")
        if any(c["Field"] == "id" and c["Type"] == "varchar(45)" for c in cols):
            await execute(db, f"ALTER TABLE {table} MODIFY id VARCHAR(80) NOT NULL")
    for table in ("flow_chart_table", "org_chart_table", "bigdata_models"):
        cols = await fetch_all(db, f"SHOW COLUMNS FROM {table}")
        if not any(c["Field"] == "revision" for c in cols):
            await execute(db, f"ALTER TABLE {table} ADD COLUMN revision BIGINT NOT NULL DEFAULT 0")
    # Expand legacy columns so UUID accounts and current demo copy can be stored.
    for table in ("todo_table", "sys_msg_table", "flow_chart_table", "org_chart_table"):
        await execute(db, f"ALTER TABLE {table} MODIFY user_id VARCHAR(80) NOT NULL")
    await execute(db, "ALTER TABLE sys_msg_table MODIFY title VARCHAR(255) NOT NULL")
    await execute(db, "ALTER TABLE sys_msg_table MODIFY content TEXT NOT NULL")
    await execute(db, "ALTER TABLE todo_table MODIFY title VARCHAR(255) NOT NULL")
    await execute(db, "ALTER TABLE todo_table MODIFY detail TEXT NOT NULL")
    for column, definition in (
        ("market_cap", "DECIMAL(30,2) NOT NULL DEFAULT 0"),
        ("volume_24h", "DECIMAL(30,2) NOT NULL DEFAULT 0"),
        ("circulating_supply", "DECIMAL(30,4) NOT NULL DEFAULT 0"),
        ("total_supply", "DECIMAL(30,4) NOT NULL DEFAULT 0"),
        ("all_time_high", "DOUBLE NOT NULL DEFAULT 0"),
        ("all_time_low", "DOUBLE NOT NULL DEFAULT 0"),
        ("is_favorite", "TINYINT NOT NULL DEFAULT 0"),
        ("owner_id", "BIGINT NOT NULL DEFAULT 0"),
    ):
        existing_columns = await fetch_all(db, "SHOW COLUMNS FROM crypto_assets")
        if column not in {str(item.get("Field")) for item in existing_columns}:
            await execute(db, f"ALTER TABLE crypto_assets ADD COLUMN {column} {definition}")
        elif column != "owner_id" and any(c["Field"] == column and c["Default"] is None for c in existing_columns):
            await execute(db, f"ALTER TABLE crypto_assets ALTER COLUMN {column} SET DEFAULT 0")
    # The legacy dump declares this table as latin1, but the Bigdata catalog
    # stores Chinese demo names and must remain safe for future writes.
    await execute(db, "ALTER TABLE crypto_assets CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    for table in ("ai_status_table", "virtual_status_table", "virtual_type_table", "physical_category_table"):
        existing_columns = await fetch_all(db, f"SHOW COLUMNS FROM {table}")
        if "sort" not in {str(item.get("Field")) for item in existing_columns}:
            await execute(db, f"ALTER TABLE {table} ADD COLUMN sort INT NOT NULL DEFAULT 0")
    await seed_bigdata_catalog(db)


async def seed_bigdata_catalog(db: AsyncSession):
    seed_tables = [
        ("ai_property_table", "SELECT COUNT(1) AS total FROM ai_property_table", [
            ["ai-customer-profile", "用户画像分析模型", "Customer Profile Model", "大模型", 2, "画像,标签", "数据中台", now_text(), now_text(), "用于用户分群与偏好分析的演示模型。", "应用中", 2, 8, 32000],
            ["ai-order-risk", "订单风险识别", "Order Risk Detection", "机器学习", 1, "风控,订单", "风控中心", now_text(), now_text(), "识别异常订单的演示资产。", "应用中", 1, 4, 16000],
        ], """INSERT INTO ai_property_table
            (id,cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,input_price,output_price,context_length)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""),
        ("physical_assets", "SELECT COUNT(1) AS total FROM physical_assets", [
            ["machine-edge-01", "边缘计算节点 A01", "服务器", "联想", "SR650", "SN-DEMO-001", "数据采集节点演示资产", "", "2024-01-01", 28600, now_text(), now_text()],
            ["machine-storage-02", "分析存储节点 B02", "存储设备", "浪潮", "AS13000", "SN-DEMO-002", "离线分析存储演示资产", "", "2024-02-01", 41800, now_text(), now_text()],
        ], """INSERT INTO physical_assets
            (id,name,category,brand,model,serial_number,remark,img,purchase_date,purchase_price,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"""),
        ("crypto_assets", "SELECT COUNT(1) AS total FROM crypto_assets", [
            ["virtual-btc-demo", "BTC-DEMO", "比特币（演示）", "Bitcoin", "coin", "", 8, 680000, 1.8, 0, 0, 21000000, 21000000, 680000, 600000, 0, "system", "应用中", now_text(), now_text()],
            ["virtual-eth-demo", "ETH-DEMO", "以太坊（演示）", "Ethereum", "coin", "", 18, 18000, -0.6, 0, 0, 120000000, 120000000, 18000, 16000, 0, "system", "应用中", now_text(), now_text()],
        ], """INSERT INTO crypto_assets
            (id,symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,market_cap,volume_24h,
             circulating_supply,total_supply,all_time_high,all_time_low,is_favorite,owner_id,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""),
    ]
    for table, count_sql, rows, insert_sql in seed_tables:
        count = await fetch_one(db, count_sql)
        if int((count or {}).get("total", 0)) == 0:
            for row in rows:
                await execute(db, insert_sql, row)

    asset_count = await fetch_one(db, "SELECT COUNT(1) AS total FROM bigdata_assets")
    if int((asset_count or {}).get("total", 0)) == 0:
        today = now_text()
        demo_assets = [
            ["demo-data-profile", "用户画像标签库", 82000, "数据中台", json.dumps(["标签", "画像"], ensure_ascii=False), "数据资产", "数据集", 1, "应用中", "李明", "沉淀用户行为和偏好的标准化标签数据集。", today, today, 1],
            ["demo-data-supply", "供应链知识图谱", 236000, "产业数据中心", json.dumps(["图谱", "供应链"], ensure_ascii=False), "数据资产", "知识图谱", 2, "已下架", "赵敏", "供应商、商品与订单关系网络的演示目录项。", today, today, 1],
            ["demo-ai-customer", "用户画像分析模型", 100000, "智能孵化基地", json.dumps(["大模型", "AI研发"], ensure_ascii=False), "AI资产", "模型服务", 2, "应用中", "王惊涛", "面向企业知识问答与智能分析的演示模型资产。", today, today, 1],
            ["demo-virtual-coin", "大水币", 450000, "加密资产管理部", json.dumps(["加密货币", "虚拟货币"], ensure_ascii=False), "虚拟资产", "数字货币", 3, "封闭中", "王惊涛", "仅用于功能测试的模拟加密资产，不代表真实资产。", today, today, 1],
        ]
        for row in demo_assets:
            await execute(db, """INSERT INTO bigdata_assets
                (id,name,price,source,tags,type,category,level,status,liable_name,description,create_time,update_time,is_demo)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", row)

    chart_seeds = [
        ("chart_daily_user_stats", "SELECT COUNT(1) AS total FROM chart_daily_user_stats", "INSERT INTO chart_daily_user_stats (day_index,user_count) VALUES (?,?)", [[1, 920], [2, 1080], [3, 1180], [4, 1010], [5, 1320], [6, 760], [7, 640]]),
        ("chart_domain_distribution", "SELECT COUNT(1) AS total FROM chart_domain_distribution", "INSERT INTO chart_domain_distribution (domain_key,value,sort) VALUES (?,?,?)", [["金融", 1048, 1], ["工业", 735, 2], ["农业", 310, 3], ["政务", 520, 4]]),
        ("chart_region_stats", "SELECT COUNT(1) AS total FROM chart_region_stats", "INSERT INTO chart_region_stats (region_key,value,sort) VALUES (?,?,?)", [["北京", 260, 1], ["上海", 200, 2], ["广州", 150, 3], ["深圳", 180, 4], ["成都", 110, 5]]),
        ("chart_module_usage", "SELECT COUNT(1) AS total FROM chart_module_usage", "INSERT INTO chart_module_usage (module_key,value,sort) VALUES (?,?,?)", [["数字资产", 1048, 1], ["数据看板", 735, 2], ["模型构建", 580, 3], ["文件管理", 410, 4]]),
        ("chart_map_point", "SELECT COUNT(1) AS total FROM chart_map_point", "INSERT INTO chart_map_point (lng,lat,color,sort) VALUES (?,?,?,?)", [[121.47, 31.23, "#f34e2b", 1], [116.4, 39.9, "#4ab2e5", 2], [113.26, 23.13, "#f56f1c", 3], [104.07, 30.67, "#96cc34", 4]]),
        ("chart_map_line", "SELECT COUNT(1) AS total FROM chart_map_line", "INSERT INTO chart_map_line (from_lng,from_lat,to_lng,to_lat,color,sort) VALUES (?,?,?,?,?,?)", [[116.4, 39.9, 121.47, 31.23, "#4ab2e5", 1], [113.26, 23.13, 121.47, 31.23, "#f56f1c", 2], [104.07, 30.67, 121.47, 31.23, "#96cc34", 3]]),
    ]
    for _table, count_sql, insert_sql, rows in chart_seeds:
        count = await fetch_one(db, count_sql)
        if int((count or {}).get("total", 0)) == 0:
            for row in rows:
                await execute(db, insert_sql, row)
    for table, rows in (
        ("ai_status_table", [["应用中", "应用中", 1], ["封闭中", "封闭中", 2], ["已下架", "已下架", 3]]),
        ("virtual_status_table", [["应用中", "应用中", 1], ["已下架", "已下架", 2]]),
        ("virtual_type_table", [["coin", "数字货币", 1], ["nft", "数字藏品", 2]]),
        ("physical_category_table", [["服务器", "服务器", 1], ["存储设备", "存储设备", 2], ["网络设备", "网络设备", 3]]),
    ):
        count = await fetch_one(db, f"SELECT COUNT(1) AS total FROM {table}")
        if int((count or {}).get("total", 0)) == 0:
            for row in rows:
                await execute(db, f"INSERT INTO {table} (value,label,sort) VALUES (?,?,?)", row)
    growth = await fetch_one(db, "SELECT COUNT(1) AS total FROM chart_asset_growth")
    if int((growth or {}).get("total", 0)) == 0:
        for asset_key, base in (("比特币", 120), ("以太坊", 220), ("狗狗币", 150), ("莱特币", 320), ("瑞波币", 820)):
            for month in range(1, 13):
                await execute(db, "INSERT INTO chart_asset_growth (asset_key,month_index,value) VALUES (?,?,?)", [asset_key, month, base + ((month * 37) % 180)])


async def seed_bigdata_user(db: AsyncSession, user_id: str):
    todo_count = await fetch_one(db, "SELECT COUNT(1) AS total FROM todo_table WHERE user_id = ?", [user_id])
    if int((todo_count or {}).get("total", 0)) == 0:
        now = now_text()
        for index, title, detail, status, level in (
            (1, "完成数据质量检查", "运行现有规则并查看异常记录。", "待处理", 1),
            (2, "完善数据管道模型", "补充数据源与加工节点说明。", "进行中", 2),
            (3, "复核资产目录样例", "确认演示资产字段与归属信息。", "待处理", 3),
        ):
            await execute(db, "INSERT IGNORE INTO todo_table (id,create_at,update_at,user_id,title,detail,status,level) VALUES (?,?,?,?,?,?,?,?)", [f"demo-todo-{user_id[:24]}-{index}", now, now, user_id, title, detail, status, level])
    message_count = await fetch_one(db, "SELECT COUNT(1) AS total FROM sys_msg_table WHERE user_id = ?", [user_id])
    if int((message_count or {}).get("total", 0)) == 0:
        now = now_text()
        for index, title, content, status in (
            (1, "大数据工作台已就绪", "待办、消息和模型数据会保存到当前账号下。", 0),
            (2, "演示数据已加载", "看板和资产目录中的初始化记录均已标记为演示数据。", 0),
            (3, "文件上传提示", "上传文件仅对当前账号可见，支持暂停、继续和内容去重。", 1),
        ):
            await execute(db, "INSERT IGNORE INTO sys_msg_table (id,user_id,title,content,msg_status,create_at,update_at) VALUES (?,?,?,?,?,?,?)", [f"demo-msg-{user_id[:24]}-{index}", user_id, title, content, status, now, now])

    quality_count = await fetch_one(db, "SELECT COUNT(1) AS total FROM bigdata_quality_checks WHERE user_id = ?", [user_id])
    if int((quality_count or {}).get("total", 0)) == 0:
        now = now_text()
        for index, name, source, rule, score, issues, status, owner in (
            (1, "用户画像标签库", "dws_user_profile", "完整性校验", 98.6, 3, "正常", "李明"),
            (2, "订单明细数据集", "dwd_order_detail", "唯一性校验", 91.2, 26, "待整改", "周凯"),
            (3, "供应链知识图谱", "ads_supply_graph", "一致性校验", 95.8, 8, "待整改", "赵敏"),
            (4, "交易行情快照", "ods_market_tick", "及时性校验", 99.9, 0, "正常", "王强"),
        ):
            await execute(db, """INSERT IGNORE INTO bigdata_quality_checks
                (id,user_id,name,source,rule,score,issues,status,owner,checked_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                [f"demo-quality-{user_id[:20]}-{index}", user_id, name, source, rule, score, issues, status, owner, now])

    alert_count = await fetch_one(db, "SELECT COUNT(1) AS total FROM bigdata_alerts WHERE user_id = ?", [user_id])
    if int((alert_count or {}).get("total", 0)) == 0:
        now = now_text()
        for index, title, detail, level, source, status in (
            (1, "订单明细数据质量下降", "唯一性规则检测到 26 条重复记录，请及时处理。", "高", "数据质量中心", "待确认"),
            (2, "实时数据管道延迟", "演示检测：数据处理延迟超过阈值。", "高", "实时数据平台", "处理中"),
            (3, "API 调用量达到阈值", "演示监控：API 调用量达到日配额的 80%。", "中", "服务监控", "待确认"),
            (4, "数据日报生成完成", "昨日数据质量日报已生成，综合评分 96.8 分。", "低", "系统通知", "已关闭"),
        ):
            await execute(db, """INSERT IGNORE INTO bigdata_alerts
                (id,user_id,title,detail,level,source,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                [f"demo-alert-{user_id[:20]}-{index}", user_id, title, detail, level, source, status, now, now])

    initialized = await execute(
        db,
        "INSERT IGNORE INTO bigdata_model_seed_users (user_id,initialized_at) VALUES (?,?)",
        [user_id, now_text()],
    )
    if initialized:
        for kind, table in (("flow", "flow_chart_table"), ("org", "org_chart_table")):
            count = await fetch_one(db, f"SELECT COUNT(1) AS total FROM {table} WHERE user_id = ?", [user_id])
            if int((count or {}).get("total", 0)) > 0:
                continue
            legacy = await fetch_all(db, f"SELECT name,cname,ename,graph_json FROM {table} WHERE user_id IN ('00001','') ORDER BY update_at DESC")
            if not legacy:
                label = "商品上架流程" if kind == "flow" else "组织架构图"
                legacy = [{"name": label, "cname": label, "ename": label, "graph_json": '{"cells":[]}'}]
            now = now_text()
            for index, model in enumerate(legacy[:4], start=1):
                model_id = f"demo-{user_id[:18]}-{kind}-{index}"
                await execute(db, f"""INSERT IGNORE INTO {table}
                    (id,user_id,name,cname,ename,graph_json,create_at,update_at)
                    VALUES (?,?,?,?,?,?,?,?)""",
                    [model_id, user_id, model.get("name") or kind, model.get("cname") or model.get("name") or kind,
                     model.get("ename") or model.get("name") or kind, model.get("graph_json") or '{"cells":[]}', now, now])

        kind, label = "mind", "用户画像分析"
        count = await fetch_one(db, "SELECT COUNT(1) AS total FROM bigdata_models WHERE user_id = ? AND kind = ?", [user_id, kind])
        if int((count or {}).get("total", 0)) == 0:
            cells = [{"id": "root", "shape": "ellipse", "x": 300, "y": 160, "width": 150, "height": 60, "label": "用户画像"}]
            now = now_text()
            await execute(db, """INSERT IGNORE INTO bigdata_models
                (id,user_id,kind,name,cname,ename,graph_json,create_at,update_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                [f"demo-{user_id[:18]}-{kind}-1", user_id, kind, label, label, label,
                 json.dumps({"cells": cells}, ensure_ascii=False), now, now])


async def prepare_bigdata_request(
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    user_id = str(auth[0]["id"])
    if not await fetch_one(db, "SELECT user_id FROM bigdata_user_init WHERE user_id=?", [user_id]):
        async with atomic_write(db):
            if await execute(db, "INSERT IGNORE INTO bigdata_user_init (user_id) VALUES (?)", [user_id]):
                await seed_bigdata_user(db, user_id)
    return auth


async def initialize_user_default_assets(db: AsyncSession, user_id: str) -> dict[str, int]:
    templates = {
        "ai_property_table": (
            "cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,"
            "input_price,output_price,context_length"
        ),
        "physical_assets": (
            "name,category,brand,model,serial_number,remark,img,purchase_date,purchase_price,created_at,updated_at"
        ),
        "crypto_assets": (
            "symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,market_cap,"
            "volume_24h,circulating_supply,total_supply,all_time_high,all_time_low,is_favorite,status,created_at,updated_at"
        ),
        "bigdata_assets": (
            "name,price,source,tags,type,category,level,status,liable_name,description,create_time,update_time,is_demo"
        ),
    }
    copied: dict[str, int] = {}
    for table, columns in templates.items():
        copied[table] = await execute(
            db,
            f"""INSERT IGNORE INTO {table} (id,owner_id,{columns})
                SELECT SHA2(CONCAT(?, ':', id),256),?,{columns}
                FROM {table} WHERE owner_id IS NULL OR owner_id IN ('system','0','')""",
            [user_id, user_id],
        )
    return copied


router = APIRouter(dependencies=[Depends(prepare_bigdata_request)])


def ok(data: Any = NO_DATA):
    result = {"code": 200, "msg": "success"}
    if data is not NO_DATA:
        result["data"] = data
    return result


def err(code: int, message: str):
    return {"code": code, "msg": message}


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def json_value(value: Any):
    if value is None:
        return None
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return None


def parse_json(value: Any):
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


async def list_assets(
    db: AsyncSession,
    table: str,
    columns: str,
    filters: list[tuple[str, Any]],
    page: int,
    page_size: int,
    order_by: str,
):
    conditions = []
    params: list[Any] = []
    for condition, value in filters:
        if value is not None:
            conditions.append(condition)
            params.extend(value if isinstance(value, tuple) else [value])
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    total_row = await fetch_one(db, f"SELECT COUNT(1) AS total FROM {table}{where}", params)
    rows = await fetch_all(
        db,
        f"SELECT {columns} FROM {table}{where} ORDER BY {order_by} DESC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    )
    return {"list": rows, "total": int((total_row or {}).get("total", 0)), "page": page, "pageSize": page_size}


@router.post("/assets/initialize-defaults")
async def initialize_default_assets(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        async with atomic_write(db):
            copied = await initialize_user_default_assets(db, str(auth[0]["id"]))
        return ok({"copied": copied})
    except Exception:
        await db.rollback()
        return err(500, "default assets could not be initialized")


@router.get("/assets")
async def asset_catalog(
    name: str | None = None,
    type: str | None = None,
    status: str | None = None,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    conditions, params = ["owner_id = ?"], [auth[0]["id"]]
    for column, value in (("name", name), ("type", type), ("status", status)):
        if value and value != "全部":
            conditions.append(f"{column} LIKE ?" if column == "name" else f"{column} = ?")
            params.append(f"%{value}%" if column == "name" else value)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    try:
        rows = await fetch_all(db, f"""SELECT id,name,price,source,tags,type,category,level,status,
            liable_name,description,create_time,update_time,is_demo
            FROM bigdata_assets{where} ORDER BY update_time DESC,id ASC""", params)
        for row in rows:
            row["tags"] = parse_json(row.get("tags")) or []
            row["demo"] = bool(row.pop("is_demo", 0))
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


class CatalogAsset(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=255)
    price: float = Field(default=0, ge=0)
    level: int = Field(default=3, ge=1, le=3)
    source: str = Field(default="", max_length=255)
    tags: list[str] = Field(default_factory=list, max_length=100)
    type: str = Field(default="数据资产", max_length=80)
    category: str = Field(default="", max_length=120)
    status: str = Field(default="应用中", max_length=50)
    liable_name: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=10000)


async def insert_asset(db, owner, asset, row_id, *, skip_existing=False):
    now = now_text()
    values = asset.model_dump()
    values.update(id=row_id, owner_id=owner, create_time=now, update_time=now, is_demo=0)
    columns = tuple(values)
    params = [json_value(val) if key == "tags" else val for key, val in values.items()]
    sql = f"INSERT INTO bigdata_assets ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})"
    if skip_existing:
        sql += " ON DUPLICATE KEY UPDATE id=id"
    await execute(db, sql, params)
    values.pop("owner_id")
    values.pop("is_demo")
    return {**values, "demo": False}


@router.post("/assets")
async def create_catalog_asset(asset: CatalogAsset, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    return ok(await insert_asset(db, auth[0]["id"], asset, str(uuid.uuid4())))


@router.post("/assets/import")
async def import_assets(records: list[dict[str, Any]], auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    if not 1 <= len(records) <= 1000:
        return err(422, "每次请导入 1 到 1000 行")
    assets = []
    for n, record in enumerate(records, 1):
        try:
            assets.append(CatalogAsset.model_validate(record))
        except ValidationError as exc:
            return err(422, f"第 {n} 条记录的 {exc.errors()[0]['loc'][0]} 无效，请检查后重试")
    owner = str(auth[0]["id"])
    batch = hashlib.sha256(json_value([a.model_dump() for a in assets]).encode()).hexdigest()
    async with atomic_write(db):
        for i, asset in enumerate(assets):
            row_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{owner}/{batch}/{i}"))
            await insert_asset(db, owner, asset, row_id, skip_existing=True)
    return ok({"processed": len(assets)})


@router.put("/assets/{asset_id}")
async def update_catalog_asset(
    asset_id: str,
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    allowed = tuple(CatalogAsset.model_fields)
    try:
        body = CatalogAsset.model_validate({"name": "partial", **body}).model_dump(include=set(body))
    except ValidationError:
        return err(422, "资产字段格式错误")
    updates = [(key, json_value(body[key]) if key == "tags" else body[key]) for key in allowed if key in body]
    if not updates:
        return err(422, "no fields to update")
    updates.append(("update_time", now_text()))
    try:
        await execute(
            db,
            f"UPDATE bigdata_assets SET {','.join(f'{key} = ?' for key, _ in updates)} WHERE id = ? AND owner_id = ?",
            [value for _, value in updates] + [asset_id, auth[0]["id"]],
        )
        row = await fetch_one(db, """SELECT id,name,price,source,tags,type,category,level,status,
            liable_name,description,create_time,update_time,is_demo FROM bigdata_assets WHERE id = ? AND owner_id = ?""",
            [asset_id, auth[0]["id"]])
        if not row:
            return err(404, "asset not found")
        row["tags"] = parse_json(row.get("tags")) or []
        row["demo"] = bool(row.pop("is_demo", 0))
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.delete("/assets/{asset_id}")
async def delete_catalog_asset(
    asset_id: str,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    try:
        removed = await execute(db, "DELETE FROM bigdata_assets WHERE id = ? AND owner_id = ?", [asset_id, auth[0]["id"]])
        return ok({"removed": removed}) if removed else err(404, "asset not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/quality/list")
async def quality_list(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        rows = await fetch_all(db, "SELECT id AS `key`,name,source,rule,score,issues,status,owner,checked_at AS checked FROM bigdata_quality_checks WHERE user_id = ? ORDER BY checked_at DESC", [auth[0]["id"]])
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/quality/check")
async def run_quality_checks(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    user_id, now = auth[0]["id"], now_text()
    try:
        rows = await fetch_all(db, "SELECT id,issues FROM bigdata_quality_checks WHERE user_id = ?", [user_id])
        for row in rows:
            issues = max(0, int(row.get("issues") or 0) + random.choice([-1, 0, 0, 1]))
            score = round(max(70, min(100, 100 - issues * 0.34)), 1)
            status = "正常" if issues <= 3 else "待整改"
            await execute(db, "UPDATE bigdata_quality_checks SET issues=?,score=?,status=?,checked_at=? WHERE id=? AND user_id=?", [issues, score, status, now, row["id"], user_id])
        return ok({"checked": len(rows), "checkedAt": now})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/alerts/list")
async def alerts_list(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        rows = await fetch_all(db, "SELECT id,title,detail,level,source,status,created_at AS time FROM bigdata_alerts WHERE user_id = ? ORDER BY created_at DESC", [auth[0]["id"]])
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/alerts/check")
async def check_alert_rules(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    user_id, now = auth[0]["id"], now_text()
    try:
        pending = await fetch_one(db, "SELECT COUNT(1) AS total FROM bigdata_alerts WHERE user_id = ? AND status = '待确认'", [user_id])
        return ok({"checked": int((pending or {}).get("total", 0)), "checkedAt": now, "message": "演示规则检查完成"})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/alerts/{alert_id}/status")
async def update_alert_status(alert_id: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    status = str(body.get("status") or "")
    if status not in {"待确认", "处理中", "已关闭"}:
        return err(422, "invalid status")
    try:
        affected = await execute(db, "UPDATE bigdata_alerts SET status=?,updated_at=? WHERE id=? AND user_id=?", [status, now_text(), alert_id, auth[0]["id"]])
        row = await fetch_one(db, "SELECT id,title,detail,level,source,status,created_at AS time FROM bigdata_alerts WHERE id=? AND user_id=?", [alert_id, auth[0]["id"]])
        return ok(row) if row else err(404, "alert not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/chart/overview")
async def chart_overview(db: AsyncSession = Depends(get_db)):
    try:
        daily = await fetch_all(db, "SELECT day_index,user_count FROM chart_daily_user_stats ORDER BY day_index ASC")
        domains = await fetch_all(db, "SELECT domain_key,value FROM chart_domain_distribution ORDER BY sort ASC,id ASC")
        regions = await fetch_all(db, "SELECT region_key,value FROM chart_region_stats ORDER BY sort ASC,id ASC")
        modules = await fetch_all(db, "SELECT module_key,value FROM chart_module_usage ORDER BY sort ASC,id ASC")
        growth = await fetch_all(db, "SELECT asset_key,month_index,value FROM chart_asset_growth ORDER BY asset_key ASC,month_index ASC")
        points = await fetch_all(db, "SELECT lng,lat,color FROM chart_map_point ORDER BY sort ASC,id ASC")
        lines = await fetch_all(db, "SELECT from_lng,from_lat,to_lng,to_lat,color FROM chart_map_line ORDER BY sort ASC,id ASC")
        daily_values = [0] * 7
        for row in daily:
            index = int(row["day_index"])
            if 1 <= index <= 7:
                daily_values[index - 1] = int(row["user_count"] or 0)
        growth_map: dict[str, list[int]] = {}
        for row in growth:
            key = str(row["asset_key"] or "")
            growth_map.setdefault(key, [0] * 12)
            month = int(row["month_index"])
            if 1 <= month <= 12:
                growth_map[key][month - 1] = int(row["value"] or 0)
        return ok(
            {
                "dailyUserValues": daily_values,
                "applicationDomainDistribution": [{"key": str(row["domain_key"] or ""), "value": int(row["value"] or 0)} for row in domains],
                "mainRegions": [{"key": str(row["region_key"] or ""), "value": int(row["value"] or 0)} for row in regions],
                "moduleUsageDistribution": [{"key": str(row["module_key"] or ""), "value": int(row["value"] or 0)} for row in modules],
                "mainAssetGrowth": [{"key": key, "values": growth_map[key]} for key in sorted(growth_map)],
                "map": {
                    "points": [
                        {"value": [float(row["lng"] or 0), float(row["lat"] or 0)], **({"itemStyle": {"color": row["color"]}} if row.get("color") else {})}
                        for row in points
                    ],
                    "lines": [
                        {
                            "coords": [[float(row["from_lng"] or 0), float(row["from_lat"] or 0)], [float(row["to_lng"] or 0), float(row["to_lat"] or 0)]],
                            **({"lineStyle": {"color": row["color"]}} if row.get("color") else {}),
                        }
                        for row in lines
                    ],
                },
            }
        )
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/dict/{kind}")
async def dictionary(kind: str, db: AsyncSession = Depends(get_db)):
    tables = {
        "aiStatus": "ai_status_table",
        "virtualStatus": "virtual_status_table",
        "virtualType": "virtual_type_table",
        "physicalCategory": "physical_category_table",
    }
    table = tables.get(kind)
    if not table:
        return err(404, "not found")
    try:
        return ok(await fetch_all(db, f"SELECT value,label FROM {table} ORDER BY id ASC"))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/aiPropertyList")
async def ai_property_list(
    page: int = 1,
    pageSize: int = 10,
    id: str | None = None,
    level: int | None = None,
    tags: str | None = None,
    status: str | None = None,
    name: str | None = None,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    filters = [
        ("owner_id = ?", auth[0]["id"]),
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("level = ?", level),
        ("tags LIKE ?", (f"%{tags}%",) if tags else None),
        ("(status = ? OR status = (SELECT label FROM ai_status_table WHERE value = ? LIMIT 1))", (status, status) if status else None),
        ("(cname LIKE ? OR ename LIKE ?)", (f"%{name}%", f"%{name}%") if name else None),
    ]
    try:
        data = await list_assets(
            db, "ai_property_table",
            "id,cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,context_length",
            filters, max(1, page), max(1, pageSize), "update_time",
        )
        return ok(data)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createAiProperty")
async def create_ai_property(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    now = now_text()
    values = [
        body.get("id"), auth[0]["id"], body.get("cname") or "", body.get("ename") or "", body.get("type") or "",
        int(body.get("level") or 3), body.get("tags") or "", body.get("department_ename") or "",
        now, now, body.get("remark") or "", body.get("status") or "",
        int(body.get("input_price") or 0), int(body.get("output_price") or 0), int(body.get("context_length") or 0),
    ]
    try:
        await execute(db, """INSERT INTO ai_property_table
            (id,owner_id,cname,ename,type,level,tags,department_ename,update_time,create_time,remark,status,input_price,output_price,context_length)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updateAiProperty")
async def update_ai_property(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    values = [
        body.get("cname") or "", body.get("ename") or "", body.get("type") or "", int(body.get("level") or 3),
        body.get("tags") or "", body.get("department_ename") or "", now_text(), body.get("remark") or "",
        body.get("status") or "", int(body.get("input_price") or 0), int(body.get("output_price") or 0),
        int(body.get("context_length") or 0), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE ai_property_table SET cname=?,ename=?,type=?,level=?,tags=?,department_ename=?,
            update_time=?,remark=?,status=?,input_price=?,output_price=?,context_length=? WHERE id=? AND owner_id=?""",
            values + [auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteAiProperty")
async def delete_ai_property(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        affected = await execute(db, "DELETE FROM ai_property_table WHERE id = ? AND owner_id = ?", [body["id"], auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/physicalAssetList")
async def physical_asset_list(
    page: int = 1, pageSize: int = 10, id: str | None = None, name: str | None = None,
    category: str | None = None, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db),
):
    filters = [
        ("owner_id = ?", auth[0]["id"]),
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("name LIKE ?", (f"%{name}%",) if name else None),
        ("(category = ? OR category = (SELECT label FROM physical_category_table WHERE value = ? LIMIT 1))", (category, category) if category else None),
    ]
    try:
        return ok(await list_assets(db, "physical_assets", "id,name,category,brand,model,purchase_price,created_at,updated_at", filters, max(1, page), max(1, pageSize), "updated_at"))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createPhysicalAsset")
async def create_physical_asset(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    now = now_text()
    values = [
        body["id"], auth[0]["id"], body.get("name") or "", body.get("category") or "", body.get("brand") or "", body.get("model") or "",
        body.get("serial_number") or "", body.get("remark") or "", body.get("img") or "", body.get("purchase_date") or datetime.now().date().isoformat(),
        float(body.get("purchase_price") or 0), now, now,
    ]
    try:
        await execute(db, """INSERT INTO physical_assets
            (id,owner_id,name,category,brand,model,serial_number,remark,img,purchase_date,purchase_price,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updatePhysicalAsset")
async def update_physical_asset(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    values = [
        body.get("name") or "", body.get("category") or "", body.get("brand") or "", body.get("model") or "",
        body.get("serial_number") or "", body.get("remark") or "", body.get("img") or "", body.get("purchase_date") or None,
        float(body.get("purchase_price") or 0), now_text(), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE physical_assets SET name=?,category=?,brand=?,model=?,serial_number=?,remark=?,
            img=?,purchase_date=?,purchase_price=?,updated_at=? WHERE id=? AND owner_id=?""",
            values + [auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deletePhysicalAsset")
async def delete_physical_asset(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        affected = await execute(db, "DELETE FROM physical_assets WHERE id = ? AND owner_id = ?", [body["id"], auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/virtualAssetList")
async def virtual_asset_list(
    page: int = 1, pageSize: int = 10, id: str | None = None, name: str | None = None,
    status: str | None = None, type: str | None = None, auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    filters = [
        ("owner_id = ?", auth[0]["id"]),
        ("id LIKE ?", (f"%{id}%",) if id else None),
        ("name LIKE ?", (f"%{name}%",) if name else None),
        ("(status = ? OR status = (SELECT label FROM virtual_status_table WHERE value = ? LIMIT 1))", (status, status) if status else None),
        ("(name = ? OR chain = ? OR symbol = ?)", (type, type, type) if type else None),
    ]
    try:
        data = await list_assets(
            db, "crypto_assets",
            "id,symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,status,created_at,updated_at",
            filters, max(1, page), max(1, pageSize), "updated_at",
        )
        return ok(data)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/createVirtual")
async def create_virtual(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    now = now_text()
    values = [
        body["id"], auth[0]["id"], body.get("symbol") or "", body.get("name") or "", body.get("chain") or "", body.get("type") or "coin",
        body.get("contract_address") or "", int(body.get("decimals") or 0), float(body.get("current_price") or 0),
        float(body.get("price_change_24h") or 0), body.get("status") or "", now, now,
    ]
    try:
        await execute(db, """INSERT INTO crypto_assets
            (id,owner_id,symbol,name,chain,type,contract_address,decimals,current_price,price_change_24h,status,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        return ok()
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/updateVirtual")
async def update_virtual(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    values = [
        body.get("symbol") or "", body.get("name") or "", body.get("chain") or "", body.get("type") or "coin",
        body.get("contract_address") or "", int(body.get("decimals") or 0), float(body.get("current_price") or 0),
        float(body.get("price_change_24h") or 0), body.get("status") or "", now_text(), body["id"],
    ]
    try:
        affected = await execute(db, """UPDATE crypto_assets SET symbol=?,name=?,chain=?,type=?,contract_address=?,decimals=?,
            current_price=?,price_change_24h=?,status=?,updated_at=? WHERE id=? AND owner_id=?""",
            values + [auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteVirtual")
async def delete_virtual(
    request: Request,
    auth=Depends(bigdata_auth),
    db: AsyncSession = Depends(get_db),
):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        affected = await execute(db, "DELETE FROM crypto_assets WHERE id = ? AND owner_id = ?", [body["id"], auth[0]["id"]])
        return ok() if affected else err(404, "not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/todoList")
async def todo_list(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        return ok(await fetch_all(db, "SELECT * FROM todo_table WHERE user_id = ? ORDER BY update_at DESC", [auth[0]["id"]]))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/createTodo")
async def create_todo(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not str(body.get("title") or "").strip():
        return err(422, "title required")
    now = now_text()
    todo_id = body.get("id") or f"todo_{uuid.uuid4().hex}"
    row = {
        "id": todo_id, "create_at": now, "update_at": now, "user_id": auth[0]["id"],
        "title": str(body.get("title") or "").strip(), "detail": body.get("detail") or "",
        "status": body.get("status") or "pending", "level": int(body.get("level") or 3),
    }
    try:
        await execute(db, "INSERT INTO todo_table (id,create_at,update_at,user_id,title,detail,status,level) VALUES (?,?,?,?,?,?,?,?)", list(row.values()))
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/updateTodo")
async def update_todo(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    allowed = ("title", "detail", "status", "level")
    updates = [(key, int(body[key]) if key == "level" else body[key]) for key in allowed if key in body]
    updates.append(("update_at", now_text()))
    try:
        await execute(db, f"UPDATE todo_table SET {','.join(f'{key} = ?' for key, _ in updates)} WHERE id = ? AND user_id = ?", [value for _, value in updates] + [body["id"], auth[0]["id"]])
        row = await fetch_one(db, "SELECT * FROM todo_table WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
        return ok(row) if row else err(404, "todo not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/finishTodo")
async def finish_todo(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        await execute(db, "UPDATE todo_table SET status = ?,update_at = ? WHERE id = ? AND user_id = ?", [body.get("status") or "done", now_text(), body["id"], auth[0]["id"]])
        row = await fetch_one(db, "SELECT * FROM todo_table WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
        return ok(row) if row else err(404, "todo not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/deleteTodo")
async def delete_todo(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        removed = await execute(db, "DELETE FROM todo_table WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
        return ok({"removed": removed})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/systemMessageList")
async def system_message_list(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        return ok(await fetch_all(db, "SELECT * FROM sys_msg_table WHERE user_id = ? ORDER BY create_at DESC", [auth[0]["id"]]))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/createSystemMessage")
async def create_system_message(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    now = now_text()
    message_id = body.get("id") or f"m_{int(datetime.now().timestamp() * 1000)}"
    row = {
        "id": message_id, "user_id": auth[0]["id"], "title": body.get("title") or "",
        "content": body.get("content") or "", "msg_status": int(body.get("msg_status") or 0), "create_at": now, "update_at": now,
    }
    try:
        await execute(db, "INSERT INTO sys_msg_table (id,user_id,title,content,msg_status,create_at,update_at) VALUES (?,?,?,?,?,?,?)", list(row.values()))
        return ok(row)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/readSystemMessage")
async def read_system_message(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        await execute(db, "UPDATE sys_msg_table SET msg_status = 1,update_at = ? WHERE id = ? AND user_id = ?", [now_text(), body["id"], auth[0]["id"]])
        row = await fetch_one(db, "SELECT * FROM sys_msg_table WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
        return ok(row) if row else err(404, "system message not found")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/workbench/deleteSystemMessage")
async def delete_system_message(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        removed = await execute(db, "DELETE FROM sys_msg_table WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
        return ok({"removed": removed})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/workbench/summary")
async def workbench_summary(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        user_id = auth[0]["id"]
        todo = await fetch_one(db, "SELECT COUNT(1) AS value FROM todo_table WHERE user_id = ? AND (status IS NULL OR status NOT IN ('done','已完成'))", [user_id])
        messages = await fetch_one(db, "SELECT COUNT(1) AS value FROM sys_msg_table WHERE user_id = ? AND msg_status = 0", [user_id])
        return ok({"pendingTodoCount": int((todo or {}).get("value", 0)), "unreadMessageCount": int((messages or {}).get("value", 0))})
    except Exception:
        await db.rollback()
        return err(500, "db error")


MODEL_KINDS = {"flow", "org", "mind"}


def model_table(kind: str):
    if kind not in MODEL_KINDS:
        return None
    return ("flow_chart_table" if kind == "flow" else "org_chart_table") if kind in {"flow", "org"} else "bigdata_models"


@router.get("/modeBuild/{kind}/list")
async def modebuild_list(kind: str, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    try:
        if kind in {"flow", "org"}:
            rows = await fetch_all(
                db,
                f"SELECT id,user_id,name,cname,ename,create_at,update_at FROM {table} "
                "WHERE user_id IS NOT NULL AND user_id NOT IN ('','00001') ORDER BY update_at DESC",
            )
        else:
            rows = await fetch_all(
                db,
                "SELECT id,user_id,name,cname,ename,create_at,update_at FROM bigdata_models "
                "WHERE kind = ? AND user_id IS NOT NULL AND user_id NOT IN ('','00001') ORDER BY update_at DESC",
                [kind],
            )
        favorites = await fetch_all(
            db,
            "SELECT model_kind,model_id FROM bigdata_model_favorites WHERE user_id = ?",
            [auth[0]["id"]],
        )
        favorite_keys = {(row["model_kind"], str(row["model_id"])) for row in favorites}
        owner = str(auth[0]["id"])
        for row in rows:
            row["kind"] = kind
            row["is_mine"] = str(row.get("user_id")) == owner
            row["is_favorite"] = (kind, str(row["id"])) in favorite_keys
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/modeBuild/{kind}/detail")
async def modebuild_detail(kind: str, id: str | None = None, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    if not id:
        return err(422, "id required")
    try:
        if kind in {"flow", "org"}:
            row = await fetch_one(
                db,
                f"SELECT * FROM {table} WHERE id = ? AND user_id IS NOT NULL AND user_id NOT IN ('','00001') LIMIT 1",
                [id],
            )
        else:
            row = await fetch_one(db, "SELECT * FROM bigdata_models WHERE id = ? AND kind = ? LIMIT 1", [id, kind])
        if not row:
            return err(404, "not found")
        raw = row.get("graph_json")
        graph = parse_json(raw) if raw else {"cells": []}
        if not isinstance(graph, dict) or not isinstance(graph.get("cells"), list):
            return err(422, "已保存的模型格式不正确，已阻止覆盖")
        row["graph_json"] = graph
        row["kind"] = kind
        return ok({key: row.get(key) for key in ("id", "user_id", "kind", "name", "cname", "ename", "graph_json", "create_at", "update_at", "revision")})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/create")
async def modebuild_create(kind: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    body = await request_data(request)
    now = now_text()
    default_names = {"flow": "流程图", "org": "组织架构图", "mind": "思维导图", "pipeline": "数据管道", "topology": "服务拓扑"}
    new_id = f"{kind}_{uuid.uuid4().hex}"
    name = str(body.get("name") or body.get("cname") or default_names[kind]).strip()
    graph_json = json_value(body.get("graph_json") or {"cells": []})
    try:
        if kind in {"flow", "org"}:
            await execute(db, f"INSERT INTO {table} (id,user_id,name,cname,ename,graph_json,create_at,update_at) VALUES (?,?,?,?,?,?,?,?)", [new_id, auth[0]["id"], name, name, name, graph_json, now, now])
        else:
            await execute(db, "INSERT INTO bigdata_models (id,user_id,kind,name,cname,ename,graph_json,create_at,update_at) VALUES (?,?,?,?,?,?,?,?,?)", [new_id, auth[0]["id"], kind, name, name, name, graph_json, now, now])
        return ok({"id": new_id, "user_id": auth[0]["id"], "kind": kind, "name": name, "cname": name, "ename": name, "graph_json": parse_json(graph_json), "create_at": now, "update_at": now})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/updateMeta")
async def modebuild_update(kind: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    fields = [(field, body[field]) for field in ("name", "cname", "ename") if field in body]
    fields.append(("update_at", now_text()))
    owner = auth[0]["id"]
    try:
        if kind in {"flow", "org"}:
            await execute(db, f"UPDATE {table} SET {','.join(f'{field} = ?' for field, _ in fields)} WHERE id = ? AND user_id = ?", [value for _, value in fields] + [body["id"], owner])
            row = await fetch_one(db, f"SELECT id,user_id,name,cname,ename,create_at,update_at FROM {table} WHERE id = ? AND user_id = ?", [body["id"], owner])
        else:
            await execute(db, f"UPDATE bigdata_models SET {','.join(f'{field} = ?' for field, _ in fields)} WHERE id = ? AND user_id = ? AND kind = ?", [value for _, value in fields] + [body["id"], owner, kind])
            row = await fetch_one(db, "SELECT id,user_id,name,cname,ename,create_at,update_at FROM bigdata_models WHERE id = ? AND user_id = ? AND kind = ?", [body["id"], owner, kind])
        return ok(row) if row else err(403, "model not found or not owned by user")
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/save")
async def modebuild_save(kind: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    graph = body.get("graph_json")
    revision = body.get("revision", 0)
    if not isinstance(graph, dict) or not isinstance(graph.get("cells"), list) or type(revision) is not int:
        return err(422, "画布数据或版本不正确")
    now, owner = now_text(), auth[0]["id"]
    try:
        where = "WHERE id = ? AND user_id = ?"
        params = [body["id"], owner]
        if kind == "mind":
            where += " AND kind = ?"
            params.append(kind)
        affected = await execute(db, f"UPDATE {table} SET graph_json=?,update_at=?,revision=revision+1 "
                                 f"{where} AND revision=?", [json_value(graph), now, *params, revision])
        if not affected:
            if await fetch_one(db, f"SELECT id FROM {table} {where}", params):
                return err(409, "模型已在其他窗口更新，请保留本地草稿并重新加载")
            return err(403, "model not found or not owned by user")
        return ok({"id": body["id"], "update_at": now, "revision": revision + 1})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/{kind}/delete")
async def modebuild_delete(kind: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    table = model_table(kind)
    if not table:
        return err(404, "not found")
    body = await request_data(request)
    if not body.get("id"):
        return err(422, "id required")
    try:
        async with atomic_write(db):
            if kind in {"flow", "org"}:
                removed = await execute(db, f"DELETE FROM {table} WHERE id = ? AND user_id = ?", [body["id"], auth[0]["id"]])
            else:
                removed = await execute(db, "DELETE FROM bigdata_models WHERE id = ? AND user_id = ? AND kind = ?", [body["id"], auth[0]["id"], kind])
            if not removed:
                return err(403, "model not found or not owned by user")
            await execute(db, "DELETE FROM bigdata_model_favorites WHERE model_kind = ? AND model_id = ?", [kind, body["id"]])
        return ok({"removed": removed})
    except Exception:
        await db.rollback()
        return err(500, "db error")


async def fetch_model_record(db: AsyncSession, kind: str, model_id: str, owner_id: str | None = None):
    table = model_table(kind)
    if not table:
        return None
    if kind in {"flow", "org"}:
        sql = f"SELECT * FROM {table} WHERE id = ? AND user_id IS NOT NULL AND user_id NOT IN ('','00001')"
        params: list[Any] = [model_id]
    else:
        sql = (
            "SELECT * FROM bigdata_models WHERE id = ? AND kind = ? "
            "AND user_id IS NOT NULL AND user_id NOT IN ('','00001')"
        )
        params = [model_id, kind]
    if owner_id is not None:
        sql += " AND user_id = ?"
        params.append(owner_id)
    return await fetch_one(db, sql + " LIMIT 1", params)


def copy_graph_with_fresh_ids(source_graph: Any, target_graph: Any) -> tuple[dict[str, Any], int]:
    source = copy.deepcopy(source_graph) if isinstance(source_graph, dict) else parse_json(source_graph) or {}
    target = copy.deepcopy(target_graph) if isinstance(target_graph, dict) else parse_json(target_graph) or {}
    source_cells = source.get("cells") if isinstance(source, dict) else []
    target_cells = target.get("cells") if isinstance(target, dict) else []
    source_cells = source_cells if isinstance(source_cells, list) else []
    target_cells = target_cells if isinstance(target_cells, list) else []

    id_map: dict[str, str] = {}
    copied_cells = [copy.deepcopy(cell) for cell in source_cells if isinstance(cell, dict)]
    for cell in copied_cells:
        old_id = cell.get("id")
        new_id = str(uuid.uuid4())
        cell["id"] = new_id
        if old_id is not None:
            id_map.setdefault(str(old_id), new_id)

    for cell in copied_cells:
        for endpoint_name in ("source", "target"):
            endpoint = cell.get(endpoint_name)
            if isinstance(endpoint, dict) and endpoint.get("cell") is not None:
                old_cell_id = str(endpoint["cell"])
                if old_cell_id in id_map:
                    endpoint["cell"] = id_map[old_cell_id]
                if endpoint.get("port") is not None:
                    port_id = str(endpoint["port"])
                    for old_cell_id, new_cell_id in id_map.items():
                        if old_cell_id in port_id:
                            port_id = port_id.replace(old_cell_id, new_cell_id)
                    endpoint["port"] = port_id
        if cell.get("parent") is not None:
            cell["parent"] = id_map.get(str(cell["parent"]), cell["parent"])
        if isinstance(cell.get("children"), list):
            cell["children"] = [id_map.get(str(child), child) for child in cell["children"]]
        for position_key in ("position",):
            position = cell.get(position_key)
            if isinstance(position, dict):
                position["x"] = (position.get("x") or 0) + 40
                position["y"] = (position.get("y") or 0) + 40
        if "x" in cell or "y" in cell:
            cell["x"] = (cell.get("x") or 0) + 40
            cell["y"] = (cell.get("y") or 0) + 40
        for vertex in cell.get("vertices") or []:
            if isinstance(vertex, dict):
                vertex["x"] = (vertex.get("x") or 0) + 40
                vertex["y"] = (vertex.get("y") or 0) + 40

    return {**target, "cells": target_cells + copied_cells}, len(copied_cells)


@router.post("/modeBuild/{kind}/favorite")
async def modebuild_favorite(kind: str, request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    if not model_table(kind):
        return err(404, "not found")
    body = await request_data(request)
    model_id = str(body.get("id") or "")
    if not model_id or "favorite" not in body:
        return err(400, "id and favorite are required")
    try:
        model = await fetch_model_record(db, kind, model_id)
        if not model:
            return err(404, "model not found")
        if bool(body["favorite"]):
            await execute(
                db,
                "INSERT IGNORE INTO bigdata_model_favorites (user_id,model_kind,model_id,created_at) VALUES (?,?,?,?)",
                [auth[0]["id"], kind, model_id, now_text()],
            )
        else:
            await execute(
                db,
                "DELETE FROM bigdata_model_favorites WHERE user_id = ? AND model_kind = ? AND model_id = ?",
                [auth[0]["id"], kind, model_id],
            )
        return ok({"kind": kind, "id": model_id, "is_favorite": bool(body["favorite"])})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/copy")
async def modebuild_copy(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    source_kind = str(body.get("source_kind") or "")
    target_kind = str(body.get("target_kind") or "")
    source_id = str(body.get("source_id") or "")
    target_id = str(body.get("target_id") or "")
    if source_kind not in MODEL_KINDS or target_kind not in MODEL_KINDS or not source_id or not target_id:
        return err(400, "source and target models are required")
    if source_kind == target_kind and source_id == target_id:
        return err(400, "source and target must be different")
    owner = str(auth[0]["id"])
    try:
        source = await fetch_model_record(db, source_kind, source_id)
        target = await fetch_model_record(db, target_kind, target_id, owner)
        if not source:
            return err(404, "source model not found")
        if not target:
            return err(403, "target model must belong to the current user")
        graph_json, copied_count = copy_graph_with_fresh_ids(source.get("graph_json"), target.get("graph_json"))
        now = now_text()
        expected = target.get("revision", 0)
        if body.get("target_revision", expected) != expected:
            return err(409, "目标画布已经更新，请重新加载后复制")
        where = "WHERE id = ? AND user_id = ?"
        params = [target_id, owner]
        if target_kind == "mind":
            where += " AND kind = ?"
            params.append(target_kind)
        affected = await execute(db, f"UPDATE {model_table(target_kind)} SET graph_json=?,update_at=?,"
                                 f"revision=revision+1 {where} AND revision=?",
                                 [json_value(graph_json), now, *params, expected])
        if not affected:
            return err(409, "目标画布已变化，请重新加载后复制")
        return ok({"target_id": target_id, "copied_cells": copied_count, "update_at": now, "revision": expected + 1})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/modeBuild/clear")
async def modebuild_clear(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    owner = auth[0]["id"]
    try:
        async with atomic_write(db):
            removed = {
                "flow": await execute(db, "DELETE FROM flow_chart_table WHERE user_id = ?", [owner]),
                "org": await execute(db, "DELETE FROM org_chart_table WHERE user_id = ?", [owner]),
                "other": await execute(db, "DELETE FROM bigdata_models WHERE user_id = ?", [owner]),
            }
        removed["total"] = sum(removed.values())
        return ok(removed)
    except Exception:
        await db.rollback()
        return err(500, "db error")


def file_items_from_disk() -> list[dict[str, Any]]:
    items = []
    try:
        metadata_files = list(settings.upload_dir.glob("*.info"))
        metadata_files.extend(
            path for path in settings.upload_dir.glob("*.json")
            if not path.with_suffix(".info").exists()
        )
        for meta_path in metadata_files:
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                metadata = meta.get("MetaData") or meta.get("metadata") or {}
                name = metadata.get("name") or metadata.get("filename") or meta.get("name") or ""
                tus_id = meta_path.stem
                expected_size = int(meta.get("Size", meta.get("size")) or 0)
                offset = int(meta.get("Offset", meta.get("offset", expected_size)) or 0)
                is_tusd_info = meta_path.suffix == ".info"
                # Native .json sidecar has no Offset field; treat as complete.
                is_native = meta_path.suffix == ".json" and "Offset" not in meta and "offset" not in meta
                if bool(meta.get("SizeIsDeferred")) or (not is_tusd_info and not is_native and offset != expected_size):
                    continue
                file_path = settings.upload_dir / tus_id
                if not file_path.is_file():
                    continue
                if expected_size and file_path.stat().st_size != expected_size:
                    continue
                actual_size = file_path.stat().st_size
                items.append({
                    "hash": tus_id, "tus_id": tus_id, "name": name,
                    "extension": meta.get("extension") or Path(name).suffix.lstrip("."),
                    "size": actual_size,
                    "time": datetime.fromtimestamp(file_path.stat().st_mtime),
                    "type": metadata.get("type") or metadata.get("filetype") or "",
                })
            except (OSError, ValueError, TypeError):
                continue
    except OSError:
        return []
    return sorted(items, key=lambda item: item.get("time") or "", reverse=True)


async def scan_upload_metadata(db: AsyncSession):
    inserted = failed = 0
    from app.api.files import disk_hash
    for item in file_items_from_disk():
        try:
            item["hash"] = await disk_hash(settings.upload_dir / item["tus_id"])
            await execute(db, """INSERT INTO file_table (hash,tus_id,name,extension,size,time)
                VALUES (?,?,?,?,?,?) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),
                extension=VALUES(extension),size=VALUES(size),time=VALUES(time)""",
                [item["hash"], item["tus_id"], item["name"], item["extension"], item["size"], item["time"] or datetime.now()])
            inserted += 1
        except Exception:
            await db.rollback()
            failed += 1
    return {"inserted": inserted, "failed": failed}


@router.get("/fileList")
async def file_list(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    try:
        rows = await fetch_all(db, """SELECT f.* FROM file_table f
            INNER JOIN bigdata_file_owners o ON o.file_hash = f.hash
            WHERE o.owner_id = ? ORDER BY f.time DESC""", [auth[0]["id"]])
        if not rows:
            return ok([])
        for row in rows:
            if not row.get("extension"):
                row["extension"] = Path(row.get("name") or "").suffix.lstrip(".")
        return ok(rows)
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.get("/file/check")
async def file_check(hash: str | None = None, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    if not hash:
        return err(422, "hash required")
    try:
        row = await fetch_one(db, """SELECT f.* FROM file_table f
            INNER JOIN bigdata_file_owners o ON o.file_hash = f.hash
            WHERE f.hash = ? AND o.owner_id = ? LIMIT 1""", [hash, auth[0]["id"]])
        return ok({"exists": row is not None, "record": row})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/file/rescan")
async def file_rescan(auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    if "file_admin" not in auth[0].get("appRuleList", []):
        return err(403, "仅允许文件管理员重扫")
    try:
        return ok(await scan_upload_metadata(db))
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/savehashTofile")
async def save_hash(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    tus_id = str(body.get("tus_id") or body.get("hash") or "").strip()
    if not tus_id or Path(tus_id).name != tus_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in tus_id):
        return err(422, "valid tus_id required")
    session = await fetch_one(db, "SELECT owner_id FROM bigdata_upload_owners WHERE upload_id=? FOR UPDATE", [tus_id])
    if not session or session.get("owner_id") != str(auth[0]["id"]):
        return err(403, "上传会话无效")
    file_path = settings.upload_dir / tus_id
    meta_path = settings.upload_dir / f"{tus_id}.info"
    if not meta_path.is_file():
        meta_path = settings.upload_dir / f"{tus_id}.json"
    try:
        if not file_path.is_file() or not meta_path.is_file():
            return err(404, "uploaded file not found")
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        size = file_path.stat().st_size
        expected_size = int(metadata.get("Size", metadata.get("size")) or 0)
        offset = int(metadata.get("Offset", metadata.get("offset", size)) or 0)
        is_tusd_info = meta_path.suffix == ".info"
        # Native .json sidecar has no Offset field; completeness is verified by file size.
        is_native = meta_path.suffix == ".json" and "Offset" not in metadata and "offset" not in metadata
        # Tusd tracks the current offset in the data file size, not the .info Offset field.
        if (
            bool(metadata.get("SizeIsDeferred"))
            or (expected_size and size != expected_size)
            or (not is_tusd_info and not is_native and offset != size)
        ):
            return err(409, "upload is not complete")

        digest = hashlib.sha256()
        async with aiofiles.open(file_path, "rb") as uploaded_file:
            while chunk := await uploaded_file.read(1024 * 1024):
                digest.update(chunk)
        file_hash = digest.hexdigest()
        tus_metadata = metadata.get("MetaData") or metadata.get("metadata") or {}
        name = str(body.get("name") or tus_metadata.get("name") or tus_metadata.get("filename") or tus_id)
        extension = str(body.get("extension") or Path(name).suffix.lstrip(".")).strip()
        if extension.lower() in {"undefined", "null"}:
            extension = ""
        created_at = datetime.fromtimestamp(file_path.stat().st_mtime)

        async with atomic_write(db):
            existing = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1 FOR UPDATE", [file_hash])
            existing_tus_id = str((existing or {}).get("tus_id") or (existing or {}).get("hash") or "")
            existing_path = settings.upload_dir / existing_tus_id if existing_tus_id else None
            if existing and existing_tus_id != tus_id and existing_path and existing_path.is_file():
                await execute(db, "INSERT INTO bigdata_file_owners (owner_id,file_hash,tus_id,created_at) VALUES (?,?,?,?) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id)", [auth[0]["id"], file_hash, existing_tus_id, created_at])
                duplicate = True
            else:
                duplicate = False

                await execute(db, """INSERT INTO file_table (hash,tus_id,name,extension,size,time) VALUES (?,?,?,?,?,?)
                    ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id),name=VALUES(name),extension=VALUES(extension),
                    size=VALUES(size),time=VALUES(time)""",
                    [file_hash, tus_id, name, extension, size, created_at])
                await execute(db, "INSERT INTO bigdata_file_owners (owner_id,file_hash,tus_id,created_at) VALUES (?,?,?,?) ON DUPLICATE KEY UPDATE tus_id=VALUES(tus_id)", [auth[0]["id"], file_hash, tus_id, created_at])
        if duplicate:
            file_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            return ok({**existing, "duplicate": True})
        saved_record = await fetch_one(db, "SELECT * FROM file_table WHERE hash = ? LIMIT 1", [file_hash])
        return ok({**(saved_record or {}), "duplicate": False})
    except Exception:
        await db.rollback()
        return err(500, "db error")


@router.post("/deleteFile")
async def delete_file(request: Request, auth=Depends(bigdata_auth), db: AsyncSession = Depends(get_db)):
    body = await request_data(request)
    file_hash = body.get("hash")
    if not file_hash:
        return err(422, "hash required")
    try:
        async with atomic_write(db):
            row = await fetch_one(db, """SELECT f.* FROM file_table f
                INNER JOIN bigdata_file_owners o ON o.file_hash = f.hash
                WHERE (f.hash = ? OR f.tus_id = ?) AND o.owner_id = ? LIMIT 1 FOR UPDATE""", [file_hash, file_hash, auth[0]["id"]])
            if not row:
                return ok({"removed": 0})
            tus_id = str(row.get("tus_id") or "")
            await execute(db, "DELETE FROM bigdata_file_owners WHERE owner_id = ? AND file_hash = ?", [auth[0]["id"], row["hash"]])
            remaining = await fetch_one(db, "SELECT owner_id FROM bigdata_file_owners WHERE file_hash = ? LIMIT 1 FOR UPDATE", [row["hash"]])
            if not remaining:
                await execute(db, "DELETE FROM file_table WHERE hash = ?", [row["hash"]])
        if not remaining:
            if tus_id and Path(tus_id).name == tus_id:
                for path in (
                    settings.upload_dir / tus_id,
                    settings.upload_dir / f"{tus_id}.info",
                    settings.upload_dir / f"{tus_id}.json",
                    settings.upload_dir / f"{tus_id}.part",
                ):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
        return ok({"removed": 1})
    except Exception:
        await db.rollback()
        return err(500, "db error")
