-- Exchange 模块初始化 SQL
-- 目标数据库: intergration

CREATE DATABASE IF NOT EXISTS `intergration`
DEFAULT CHARACTER SET utf8mb4
DEFAULT COLLATE utf8mb4_general_ci;

USE `intergration`;

-- 用户表
CREATE TABLE IF NOT EXISTS `exchange_users` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
  `account` VARCHAR(64) NOT NULL COMMENT '登录账号',
  `password` VARCHAR(128) NOT NULL COMMENT '登录密码(演示环境可明文,生产请加密)',
  `token` VARCHAR(128) NOT NULL COMMENT '登录令牌',
  `role` VARCHAR(32) NOT NULL DEFAULT 'trader' COMMENT '角色',
  `status` TINYINT NOT NULL DEFAULT 1 COMMENT '状态:1启用,0禁用',
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_exchange_users_account` (`account`),
  UNIQUE KEY `uk_exchange_users_token` (`token`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='交易模块用户表';

-- 交易订单表
CREATE TABLE IF NOT EXISTS `pay_table` (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='快捷买币订单表';

-- K线数据表
CREATE TABLE IF NOT EXISTS `exchange_kline` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键ID',
  `symbol` VARCHAR(32) NOT NULL COMMENT '交易对',
  `interval_key` VARCHAR(16) NOT NULL COMMENT 'K线周期',
  `ts` INT UNSIGNED NOT NULL COMMENT '时间戳(秒)',
  `open` DECIMAL(20,8) NOT NULL COMMENT '开',
  `high` DECIMAL(20,8) NOT NULL COMMENT '高',
  `low` DECIMAL(20,8) NOT NULL COMMENT '低',
  `close` DECIMAL(20,8) NOT NULL COMMENT '收',
  `volume` DECIMAL(24,8) NOT NULL COMMENT '成交量',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_exchange_kline_symbol_interval_ts` (`symbol`, `interval_key`, `ts`),
  KEY `idx_exchange_kline_symbol_interval` (`symbol`, `interval_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='交易K线数据';

-- 初始化用户(存在则更新)
INSERT INTO `exchange_users` (`account`, `password`, `token`, `role`, `status`)
VALUES
  ('admin', 'admin', 'admin_a1b2c3d4e5f6', 'admin', 1),
  ('tenement', 'tenement', 'tenement_a1b2c3d4e5f6', 'trader', 1)
ON DUPLICATE KEY UPDATE
  `password` = VALUES(`password`),
  `token` = VALUES(`token`),
  `role` = VALUES(`role`),
  `status` = VALUES(`status`);
