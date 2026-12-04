package com.phoenix.agent.harness.tool;

import com.phoenix.agent.harness.factory.AgentToolContributor;
import com.phoenix.agent.model.AgentRuntimeConfig;
import com.phoenix.data.entity.Agent;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Component;

/**
 * 疑点确认工具装配（hitl-confirm-gate T-01）。
 *
 * <p><b>T-01 阶段的临时形态</b>：只对首个接入对象生效（审计核查智能体，agentId=25），
 * 硬编码判定，不读配置。T-04 会把它改成「运行时配置 askTools 白名单驱动」，
 * 届时本类的 {@link #supports} 改为读 {@link AgentRuntimeConfig}，硬编码常量删除。
 *
 * <p>拆成 Contributor 而不是直接 new 在 Factory 里：与知识库/取数工具同构，
 * 新增工具不触碰 Factory（既有扩展点设计）。
 */
@Slf4j
@Component
public class ConfirmFindingToolContributor implements AgentToolContributor {

    /** T-01 临时硬编码：首个接入的审计核查智能体（A1）。T-04 由配置取代。 */
    private static final Long PHASE1_AGENT_ID = 25L;

    @Override
    public String toolName() {
        return ConfirmFindingTool.TOOL_NAME;
    }

    @Override
    public boolean supports(Agent agent, AgentRuntimeConfig config) {
        return agent != null && PHASE1_AGENT_ID.equals(agent.getId());
    }

    @Override
    public Object createTool(Agent agent, AgentRuntimeConfig config) {
        log.info("[hitl] 装配疑点确认工具: agentId={}, tool={}", agent.getId(), ConfirmFindingTool.TOOL_NAME);
        return new ConfirmFindingTool();
    }
}
