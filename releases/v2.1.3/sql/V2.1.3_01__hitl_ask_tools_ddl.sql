-- hitl-confirm-gate T-04：运行配置承载 ASK 工具白名单
-- 空串 = 不启用人工确认阀门（与现状行为完全一致，R-10）
ALTER TABLE tbl_data_agent_runtime_config
    ADD COLUMN IF NOT EXISTS ask_tools varchar(500) NOT NULL DEFAULT '';

COMMENT ON COLUMN tbl_data_agent_runtime_config.ask_tools IS
    '需人工确认（ASK）的工具名，逗号分隔；空=不启用阀门（行为与现状一致）';
