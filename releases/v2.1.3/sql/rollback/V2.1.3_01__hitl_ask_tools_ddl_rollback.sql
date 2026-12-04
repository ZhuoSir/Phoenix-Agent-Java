-- 回滚 hitl-confirm-gate T-04
ALTER TABLE tbl_data_agent_runtime_config DROP COLUMN IF EXISTS ask_tools;
