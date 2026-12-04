package com.phoenix.agent.harness.service.impl;

import com.phoenix.agent.harness.service.HitlCacheService;
import com.phoenix.agent.harness.turn.HarnessTurnManager;
import jakarta.annotation.PreDestroy;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * 确认超时处置（hitl-confirm-gate T-02 / R-07）。
 *
 * <p><b>为什么需要它</b>：确认挂起时本轮会一直等下去——用户离开页面、网络断掉、或干脆没看见，
 * 会话就永远停在 TOOL 阶段。实测（2026-12-04）挂起 70s 后客户端断开，再点批准已经落不到执行。
 *
 * <p><b>处置策略</b>：超时默认 **DENY**（宁停勿错）——删除待确认项、终止本轮、把原因告知用户。
 * 不能默认允许：那等于"没人管就放行"，比不做阀门更危险。
 *
 * <p>每个会话只排一个定时器（{@link #scheduled} 去重），确认到达后定时器到点会发现 pending 已被取走而自行空转。
 * 线程池带业务命名（规范：线程池必须命名，否则日志里全是 pool-N）。
 */
@Slf4j
@Component
public class HitlConfirmTimeoutScheduler {

    private final HitlCacheService hitlCacheService;

    private final HarnessTurnManager turnManager;

    /** 确认超时秒数；默认 300（5 分钟），经 phoenix.agent.hitl.confirm-timeout-seconds 配置。 */
    private final long timeoutSeconds;

    private final ScheduledExecutorService scheduler;

    /** 已排期的会话（防同一会话重复排队）。 */
    private final Set<String> scheduled = ConcurrentHashMap.newKeySet();

    public HitlConfirmTimeoutScheduler(HitlCacheService hitlCacheService, HarnessTurnManager turnManager,
            @Value("${phoenix.agent.hitl.confirm-timeout-seconds:300}") long timeoutSeconds) {
        this.hitlCacheService = hitlCacheService;
        this.turnManager = turnManager;
        this.timeoutSeconds = timeoutSeconds <= 0 ? 300 : timeoutSeconds;
        AtomicInteger seq = new AtomicInteger(1);
        this.scheduler = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "hitl-confirm-timeout-" + seq.getAndIncrement());
            t.setDaemon(true);
            return t;
        });
        log.info("[hitl] 确认超时调度器就绪 timeoutSeconds={} action=DENY", this.timeoutSeconds);
    }

    /**
     * 为某个会话排一次超时处置（幂等：已在排队则忽略）。
     *
     * @param sessionId 会话 id
     */
    public void schedule(String sessionId) {
        if (!scheduled.add(sessionId)) {
            return;
        }
        ScheduledFuture<?> future = scheduler.schedule(() -> {
            try {
                onTimeout(sessionId);
            }
            catch (RuntimeException e) {
                log.warn("[hitl] 确认超时处置异常 session={}: {}", sessionId, e.toString());
            }
            finally {
                scheduled.remove(sessionId);
            }
        }, timeoutSeconds, TimeUnit.SECONDS);
        log.debug("[hitl] 已排期确认超时 session={}, timeoutSeconds={}, task={}", sessionId, timeoutSeconds, future);
    }

    private void onTimeout(String sessionId) {
        // 取得到 pending ⇒ 说明这段时间内没人确认；取不到 ⇒ 用户已确认或已过期，什么都不用做
        if (hitlCacheService.getAndRemovePendingConfirm(sessionId) == null) {
            return;
        }
        log.warn("[hitl] 确认超时 session={}, timeoutSeconds={}, action=DENY", sessionId, timeoutSeconds);
        boolean cancelled = turnManager.cancel(sessionId,
                "\n\n⏱ 确认超时（" + timeoutSeconds + " 秒未响应），本轮已按默认策略 DENY 终止；如需继续请重新发起。");
        if (!cancelled) {
            log.info("[hitl] 确认超时但本轮已结束，无需终止 session={}", sessionId);
        }
    }

    @PreDestroy
    public void shutdown() {
        scheduler.shutdownNow();
    }
}
