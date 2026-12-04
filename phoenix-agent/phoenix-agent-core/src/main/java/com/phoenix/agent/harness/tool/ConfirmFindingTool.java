package com.phoenix.agent.harness.tool;

import io.agentscope.core.agent.RuntimeContext;
import io.agentscope.core.message.TextBlock;
import io.agentscope.core.message.ToolResultBlock;
import io.agentscope.core.tool.ToolBase;
import io.agentscope.core.tool.ToolCallParam;
import lombok.extern.slf4j.Slf4j;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * 疑点确认窄工具（hitl-confirm-gate T-01 / R-02 R-05 R-06）。
 *
 * <p><b>为什么必须是独立工具而不是让模型走 shell：</b>
 * 框架的权限规则只能按工具名匹配（{@code ToolBase.matchRule} 默认实现 + 内置 shell 工具未重写），
 * 无法对"python finding.py --confirm"做命令内容级拦截。因此把确认动作收敛成一个**窄接口**：
 * 工具名可被 ASK 规则精确命中，而通用 shell 路径由 T-03 的一次性守卫 token 封堵。
 *
 * <p><b>身份来源（R-05）：</b>{@code confirmed_by} 一律取 {@link RuntimeContext#getUserId()}，
 * 即登录会话身份；模型入参里即便夹带 {@code by} 也会被忽略（本工具参数签名不含该字段）。
 * 取不到身份时**拒绝执行**（fail-closed），不允许退化成"匿名确认"。
 *
 * <p>本类无状态，可并发（每次调用独立进程）。
 */
@Slf4j
public class ConfirmFindingTool extends ToolBase {

    /** 工具名（ASK 规则按此名精确命中）。 */
    public static final String TOOL_NAME = "confirm_finding";

    /** 守卫 token 的环境变量名（与 finding.py 的 GUARD_ENV 必须一致）。 */
    private static final String GUARD_ENV = "PHX_CONFIRM_GUARD";

    /** 审计根目录（容器内镜像路径；可用 AUDIT_ROOT 覆盖，仅用于本地/测试）。 */
    private static final String AUDIT_ROOT_ENV = "AUDIT_ROOT";

    private static final String DEFAULT_AUDIT_ROOT = "/app/audit";

    /** 任务号与疑点号只允许安全字符，防命令注入（与 finding.py 的 TASK_ID_RE 对齐）。 */
    private static final Pattern SAFE_ID = Pattern.compile("^[A-Za-z0-9_-]{1,32}$");

    private static final int TIMEOUT_SECONDS = 120;

    /**
     * 关键：继承 {@link ToolBase} 而不是仅实现 {@code AgentTool}。
     *
     * <p>实测（2026-12-04）：框架的 {@code PermissionEngine.checkPermission} 形参是 {@code ToolBase}，
     * 而 {@code ToolBase} 才 {@code implements AgentTool}。只实现 {@code AgentTool} 的工具进不到权限检查，
     * ASK 规则对它形同虚设（首轮验证时 confirm_finding 直接执行、零确认卡）。
     * 继承 ToolBase 后该工具才进入 PermissionEngine，ASK 规则按 name 命中。
     */
    public ConfirmFindingTool() {
        super(ToolBase.builder()
            .name(TOOL_NAME)
            .description("确认一条审计疑点（需用户批准后方可执行）。由系统注入确认人身份，调用方不得传确认人。")
            .inputSchema(parameters())
            .readOnly(false)
            .concurrencySafe(false));
    }

    /** 入参 schema：taskId + findingId；**不含 by**（R-05：确认人由服务端会话身份注入）。 */
    private static Map<String, Object> parameters() {
        Map<String, Object> props = new LinkedHashMap<>();
        props.put("taskId", Map.of("type", "string", "description", "核查任务号，如 T1"));
        props.put("findingId", Map.of("type", "string", "description", "疑点编号，如 F-001"));
        Map<String, Object> schema = new LinkedHashMap<>();
        schema.put("type", "object");
        schema.put("properties", props);
        schema.put("required", List.of("taskId", "findingId"));
        return schema;
    }

    @Override
    public Mono<ToolResultBlock> callAsync(ToolCallParam param) {
        // 阻塞式进程调用放到弹性线程池，避免占用事件循环
        return Mono.fromCallable(() -> doConfirm(param)).subscribeOn(Schedulers.boundedElastic());
    }

    private ToolResultBlock doConfirm(ToolCallParam param) {
        Map<String, Object> input = param == null ? null : param.getInput();
        String taskId = asString(input, "taskId");
        String findingId = asString(input, "findingId");

        RuntimeContext ctx = param == null ? null : param.getRuntimeContext();
        String operator = ctx == null ? null : ctx.getUserId();

        // R-05：身份拿不到就拒绝（fail-closed），绝不退化成匿名确认
        if (operator == null || operator.isBlank()) {
            log.warn("[hitl] 确认被拒（无法解析登录身份）: taskId={}, findingId={}", taskId, findingId);
            return text("确认被拒：无法解析登录身份，本次确认未执行。");
        }
        if (taskId == null || !SAFE_ID.matcher(taskId).matches()) {
            log.warn("[hitl] 确认被拒（任务号非法）: taskId={}, operator={}", taskId, operator);
            return text("确认被拒：任务号非法。");
        }
        if (findingId == null || !SAFE_ID.matcher(findingId).matches()) {
            log.warn("[hitl] 确认被拒（疑点号非法）: findingId={}, operator={}", findingId, operator);
            return text("确认被拒：疑点号非法。");
        }

        Path root = Path.of(System.getenv().getOrDefault(AUDIT_ROOT_ENV, DEFAULT_AUDIT_ROOT));
        Path script = root.resolve("auditkit").resolve("finding.py");
        if (!Files.isRegularFile(script)) {
            log.error("[hitl] 确认失败（脚本缺失）: script={}, taskId={}, operator={}", script, taskId, operator);
            return text("确认失败：核查脚本不存在，请联系运维。");
        }

        long start = System.currentTimeMillis();
        try {
            ProcessBuilder pb = new ProcessBuilder("python3", script.toString(), "--task", taskId, "--confirm",
                    findingId, "--by", operator);
            // R-06/T-03：注入一次性守卫 token（随机、只存在于该子进程 env）。
            // finding.py 没有它就直接拒绝 —— 堵住"模型绕开本工具、用 shell 手敲 --confirm"的路径。
            pb.environment().put(GUARD_ENV, UUID.randomUUID().toString());
            pb.directory(root.toFile());
            pb.redirectErrorStream(true);
            Process process = pb.start();
            boolean finished = process.waitFor(TIMEOUT_SECONDS, TimeUnit.SECONDS);
            String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
            long elapsed = System.currentTimeMillis() - start;
            if (!finished) {
                process.destroyForcibly();
                log.warn("[hitl] 确认超时: taskId={}, findingId={}, operator={}, elapsedMs={}", taskId, findingId,
                        operator, elapsed);
                return text("确认超时：核查脚本未在 " + TIMEOUT_SECONDS + " 秒内返回。");
            }
            int code = process.exitValue();
            if (code == 0) {
                log.info("[hitl] 确认完成 taskId={}, findingId={}, actor={}, decision=allow, elapsedMs={}", taskId,
                        findingId, operator, elapsed);
                return text("已确认：" + findingId + "（确认人：" + operator + "）\n" + output);
            }
            log.warn("[hitl] 确认失败 taskId={}, findingId={}, actor={}, exitCode={}, elapsedMs={}", taskId, findingId,
                    operator, code, elapsed);
            return text("确认未成功（exit=" + code + "）：\n" + output);
        }
        catch (IOException e) {
            log.error("[hitl] 确认执行异常 taskId={}, findingId={}, actor={}", taskId, findingId, operator, e);
            return text("确认执行异常：" + e.getMessage());
        }
        catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            log.warn("[hitl] 确认被中断 taskId={}, findingId={}, actor={}", taskId, findingId, operator);
            return text("确认被中断。");
        }
    }

    private static String asString(Map<String, Object> input, String key) {
        if (input == null) {
            return null;
        }
        Object value = input.get(key);
        return value == null ? null : String.valueOf(value);
    }

    private static ToolResultBlock text(String content) {
        return new ToolResultBlock(null, TOOL_NAME, TextBlock.builder().text(content).build());
    }
}
