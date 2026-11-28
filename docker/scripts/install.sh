#!/usr/bin/env bash
# Phoenix 一键安装（docker-auto-pipeline T-03）——Linux/mac 目标机，九步状态机
# 用法: 解包后在包根目录执行 bash install.sh [--timeout 秒] [--project 名] [--offline]
# 幂等: 重跑自动跳过已完成步（.phoenix-install.state）；.env 已存在绝不覆盖（R-07）
# 兼容契约: bash 3.2（L-05）；失败出口唯一 phx_fail；日志全程落盘（R-09）
# shellcheck disable=SC1091
set -uo pipefail
PAYLOAD=$(cd "$(dirname "$0")" && pwd)
LIB="$PAYLOAD/docker/scripts/lib/common.sh"
[ -f "$LIB" ] || { echo "缺 lib/common.sh——请在解包后的包根目录运行本脚本" >&2; exit 2; }
# shellcheck source=lib/common.sh disable=SC1090
. "$LIB"

TOTAL=9
TIMEOUT=300; PROJECT=phoenix; OFFLINE=0; ENV_FROM=""; PORT_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --timeout) TIMEOUT="$2"; shift 2;;
    --project) PROJECT="$2"; shift 2;;
    --offline) OFFLINE=1; shift;;
    --env-from) ENV_FROM="$2"; shift 2;;   # 升级标准姿势：承接旧安装 docker/.env（密码/端口不漂移）
    --port) PORT_ARG="$2"; shift 2;;       # 仅 .env 首次生成时生效（bootstrap 隔离演练/端口冲突场景）
    --from-wsl) shift;;   # install.ps1 传入：语义与 Linux 相同（引擎装在 WSL Ubuntu 内）
    -h|--help) grep '^#' "$0" | head -5; exit 0;;
    *) echo "未知参数: $1" >&2; exit 2;;
  esac
done

export PHX_LOG_FILE="${PHX_LOG_FILE:-$HOME/.phoenix/install-$(date +%Y%m%d-%H%M%S).log}"
phx_log_init
export PHX_STATE_FILE="$PAYLOAD/.phoenix-install.state"
phx_log INFO "Phoenix 安装开始（payload=$PAYLOAD project=$PROJECT timeout=${TIMEOUT}s offline=${OFFLINE}）"

# ---- manifest 读数（无 jq 依赖，sed 抽字段） ----
[ -f "$PAYLOAD/manifest.json" ] || phx_fail 1 $TOTAL "manifest.json 缺失（不是合法安装包？）"
VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$PAYLOAD/manifest.json" | head -1)
PKGARCH=$(sed -n 's/.*"arch": *"\([^"]*\)".*/\1/p' "$PAYLOAD/manifest.json" | head -1)
[ -n "$VERSION" ] && [ -n "$PKGARCH" ] || phx_fail 1 $TOTAL "manifest 字段解析失败"

SUDO=""
port_of_env() { # 读 .env 端口（容忍行尾注释）；无则默认 9080
  local p=""
  [ -f "$PAYLOAD/docker/.env" ] && p=$(grep '^PHOENIX_HTTP_PORT=' "$PAYLOAD/docker/.env" | head -1 | cut -d= -f2 | awk '{print $1}')
  echo "${p:-9080}"
}

preflight_capabilities() { # R-03（v2.1.0）：前置能力闸——引擎类型/上下文/Compose v2，早于任何容器创建
  local stepno="$1"
  PREFLIGHT_DONE=1
  # 先确认依赖的共用函数存在：否则未定义函数(127)会被 `||` 吞成"看起来像检查失败"的误导信息
  for _fn in phx_ostype_is_linux phx_compose_v2_ok; do
    command -v "$_fn" >/dev/null 2>&1 || phx_fail "$stepno" $TOTAL "载荷内 lib/common.sh 过旧：缺少 ${_fn}（请用配套版本的 docker/scripts/lib/common.sh）"
  done
  phx_ostype_is_linux || phx_fail "$stepno" $TOTAL "引擎类型不符：需 Linux 容器引擎（Windows 容器引擎跑不了 Linux 镜像，L-12）"
  phx_log INFO "docker context=$(docker context show 2>/dev/null || echo '-')"
  if ! phx_compose_v2_ok; then
    local created
    created="$(docker ps -a --filter "name=^${PROJECT}-" -q 2>/dev/null | wc -l | tr -d ' ')"
    phx_log ERROR "已创建容器数=${created}（应为 0——本闸位于任何容器创建之前）"
    phx_fail "$stepno" $TOTAL "Compose 能力不足：需 Compose v2（docker compose）；v1 不再支持（R-03 / L-100）"
  fi
}

phx_step 1 $TOTAL "环境探测（三查制度化，L-12）" && {
  MARCH=$(uname -m)
  case "$MARCH" in x86_64) MARCH=amd64;; aarch64|arm64) MARCH=arm64;; esac
  if [ "$MARCH" != "$PKGARCH" ]; then
    if [ "${PHOENIX_ALLOW_ARCH_MISMATCH:-0}" = "1" ]; then
      phx_log WARN "架构不符但已显式允许（包=$PKGARCH 本机=\${MARCH}）——将以模拟方式运行，仅供本机验证/演练"
    else
      phx_fail 1 $TOTAL "架构不符：包=$PKGARCH 本机=${MARCH}（换对应 --arch 的包）"
    fi
  fi
  if [ "$(id -u)" -ne 0 ]; then
    command -v sudo >/dev/null 2>&1 || phx_fail 1 $TOTAL "非 root 且无 sudo"
    SUDO="sudo"
  fi
  phx_disk_ok "$PAYLOAD" 8000 || phx_log WARN "磁盘可用不足 8GB，load/up 可能失败（继续，失败时回看此处）"
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    OST=$(docker info --format '{{.OSType}}' 2>/dev/null || echo unknown)
    phx_log INFO "引擎已在: OSType=$OST Server=$(docker info --format '{{.ServerVersion}}' 2>/dev/null)"
    preflight_capabilities 1   # R-03：引擎已可用 ⇒ 最早可用点即此处（取代原先单点 windows 判断）
  else
    phx_log INFO "引擎未检测到（步骤 2 处理）"
  fi
  PORT=$(port_of_env)
  phx_step_mark 1
}

phx_step 2 $TOTAL "引擎就位" && {
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    phx_log INFO "引擎已可用，跳过安装"
  elif [ "$(uname -s)" = "Darwin" ]; then
    phx_fail 2 $TOTAL "mac 不代装引擎（A-3）：请安装 Docker Desktop 或 Colima 后重跑本脚本"
  elif ls "$PAYLOAD"/engine/docker-*-"$PKGARCH".tgz >/dev/null 2>&1; then
    # R-02（v2.1.0）：包内通用静态二进制——与发行版无关，优先于 deb/在线路径
    ENGINE_TGZ_FILE="$(ls "$PAYLOAD"/engine/docker-*-"$PKGARCH".tgz | head -1)"
    phx_log INFO "离线组件：静态二进制落地 文件=${ENGINE_TGZ_FILE} 架构=${PKGARCH}"
    phx_engine_static_install "$ENGINE_TGZ_FILE" "$SUDO" || phx_fail 2 $TOTAL "离线引擎落地失败或装后不可达（见日志；L-71/L-73）"
  elif ls "$PAYLOAD"/engine/docker-*.tgz >/dev/null 2>&1; then
    phx_fail 2 $TOTAL "离线引擎件架构不匹配：包内=$(ls "$PAYLOAD"/engine/docker-*.tgz | xargs -n1 basename | tr '\n' ' ') 需要=docker-*-${PKGARCH}.tgz（换对应架构的包）"
  elif [ "$OFFLINE" -eq 1 ] && [ -d "$PAYLOAD/engine" ] && ls "$PAYLOAD/engine"/*.deb >/dev/null 2>&1; then
    phx_log INFO "离线模式：dpkg 本地安装 engine/*.deb"
    # shellcheck disable=SC2086
    { $SUDO dpkg -i "$PAYLOAD"/engine/*.deb || $SUDO dpkg -i "$PAYLOAD"/engine/*.deb; } >>"$PHX_LOG_FILE" 2>&1 \
      || phx_fail 2 $TOTAL "deb 本地安装失败（两遍 dpkg 仍依赖不齐？见日志）"
  elif [ "$OFFLINE" -eq 1 ]; then
    phx_fail 2 $TOTAL "离线且无 engine/*.deb——参见 docs/OFFLINE-ENGINE.md 手工装引擎后重跑"
  else
    phx_log INFO "在线安装 Docker Engine（get.docker.com --mirror Aliyun；拉不到则回退国内源）"
    # --mirror Aliyun 只管 deb 包源，安装脚本本体仍在 get.docker.com（境外）⇒ 需国内回退（BUG-145）
    if curl -fsSL -m 30 https://get.docker.com -o /tmp/phx-getdocker.sh 2>/dev/null; then
      phx_log INFO "  提示：官方脚本会静默下载引擎包（apt 输出被它丢进 /dev/null），通常 2-5 分钟无输出属正常（BUG-146）"
      # shellcheck disable=SC2086
      $SUDO sh /tmp/phx-getdocker.sh --mirror Aliyun >>"$PHX_LOG_FILE" 2>&1 || phx_fail 2 $TOTAL "引擎安装脚本失败（见日志；断网请加 --offline 并备 engine/*.deb）"
    else
      phx_log WARN "get.docker.com 不可达（受限网络）——回退国内源 docker-ce@mirrors.aliyun.com"
      phx_install_docker_aliyun || phx_fail 2 $TOTAL "国内源装引擎失败（见日志 ${PHX_LOG_FILE}；断网请加 --offline 并备 engine/*.deb）"
    fi
  fi
  # BUG-178: 所有分支统一——设好并核实开机自启 + 讲清重启/休眠语义，再核验引擎可达。
  # 原先只有在线分支有 enable 且被 `|| true` 吞掉；离线 dpkg 分支连 start 都没有（离线装机后引擎不起）。
  phx_engine_autostart "$SUDO"
  $SUDO usermod -aG docker "$(id -un)" >/dev/null 2>&1 || true
  docker info >/dev/null 2>&1 || phx_fail 2 $TOTAL "引擎装后仍不可达（重开终端使 docker 组生效，或检查 systemctl status docker）"
  [ -n "${PREFLIGHT_DONE:-}" ] || preflight_capabilities 2   # R-03：引擎由本步新装 ⇒ 装好立刻做能力闸
  phx_step_mark 2
}

phx_step 3 $TOTAL "完整性校验（SHA256SUMS 全量）" && {
  BADS=$(phx_sha_check_dir "$PAYLOAD" "$PAYLOAD/SHA256SUMS"); RC=$?
  [ $RC -eq 0 ] || phx_fail 3 $TOTAL "包损坏，拒装。坏文件: $BADS"
  phx_step_mark 3
}

phx_step 4 $TOTAL "镜像 load" && {
  if docker image inspect "phoenix-backend:$VERSION" >/dev/null 2>&1 && docker image inspect "phoenix-frontend:$VERSION" >/dev/null 2>&1; then
    phx_log INFO "双镜像已在（同 tag），跳过 load"
  else
    # 数 GB 的 load 全程静默会让人以为卡死（BUG-146）：日志照存，同时透传进度到屏幕
    docker load -i "$PAYLOAD/images/phoenix-images.tar" 2>&1 | tee -a "$PHX_LOG_FILE" || phx_fail 4 $TOTAL "docker load 失败（见日志 ${PHX_LOG_FILE}）"
    docker image inspect "phoenix-backend:$VERSION" >/dev/null 2>&1 || phx_fail 4 $TOTAL "load 后仍缺 phoenix-backend:$VERSION"
  fi
  phx_step_mark 4
}

phx_step 5 $TOTAL ".env 生成/保留" && {
  ENVF="$PAYLOAD/docker/.env"
  if [ ! -f "$ENVF" ] && [ -n "$ENV_FROM" ]; then
    [ -f "$ENV_FROM" ] || phx_fail 5 $TOTAL "--env-from 指向的文件不存在: $ENV_FROM"
    cp "$ENV_FROM" "$ENVF" && chmod 600 "$ENVF"
    phx_log INFO ".env 自旧安装承接（--env-from ${ENV_FROM}）"
  fi
  if [ -f "$ENVF" ]; then
    # R-07 保留原值，但 IMAGE_TAG 必须跟随包版本（升级主键——否则旧 tag 起旧镜像，测试前自检抓出的真缺陷）
    CUR=$(grep '^IMAGE_TAG=' "$ENVF" | head -1 | cut -d= -f2 | awk '{print $1}')
    if [ "$CUR" != "$VERSION" ]; then
      sed -i.bak "s|^IMAGE_TAG=.*|IMAGE_TAG=$VERSION|" "$ENVF" && rm -f "$ENVF.bak"
      phx_log INFO ".env 已存在：IMAGE_TAG ${CUR}→$VERSION 更新，其余键保留（密码/端口不动）"
    else
      phx_log INFO ".env 已存在且 tag 一致——原值全保留（R-07）"
    fi
  else
    cp "$PAYLOAD/docker/.env.example" "$ENVF"
    if command -v openssl >/dev/null 2>&1; then PGPW=$(openssl rand -hex 16)
    else PGPW=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n'); fi
    sed -i.bak "s|^IMAGE_TAG=.*|IMAGE_TAG=$VERSION|" "$ENVF"
    sed -i.bak "s|^PG_PASSWORD=.*|PG_PASSWORD=$PGPW|" "$ENVF"
    [ -n "$PORT_ARG" ] && sed -i.bak "s|^PHOENIX_HTTP_PORT=.*|PHOENIX_HTTP_PORT=$PORT_ARG|" "$ENVF"
    rm -f "$ENVF.bak"; chmod 600 "$ENVF"
    echo "$PGPW" > "$PAYLOAD/.phoenix-pgpassword"; chmod 600 "$PAYLOAD/.phoenix-pgpassword"
    phx_log INFO ".env 已生成（IMAGE_TAG=${VERSION}，PG_PASSWORD 随机——仅收据卡回显一次）"
  fi
  phx_step_mark 5
}

# BUG-183：compose up **必须每次真跑** —— `up -d` 会比对镜像 ID，镜像变了就重建容器；
# 而它一旦被状态机标成"已完成"就会跳过 ⇒ 重打包后容器仍跑旧镜像（实测：新镜像 10:19 已就绪、
# 线上容器却是 19 小时前的旧产物，于是修好的前端"看起来没生效"）。故本步不入状态机。
phx_log INFO "====> 步骤 6/$TOTAL: compose up（项目名 ${PROJECT}，每次必跑：镜像变了要重建容器）"
# R-03（v2.1.0）：只认 Compose v2 —— v1 回退分支已删除（前置能力闸已在步骤 1/2 拦下；此处为兜底二道闸）
DC="docker compose"
docker compose version >/dev/null 2>&1 || phx_fail 6 $TOTAL "Compose v2 不可用（前置闸因断点续传被跳过时由此拦下）——见日志指引（R-03）"
( cd "$PAYLOAD/docker" && $DC -p "$PROJECT" up -d ) >>"$PHX_LOG_FILE" 2>&1 || phx_fail 6 $TOTAL "compose up 失败（见日志）"
echo "$PROJECT" > "$PAYLOAD/.phoenix-project"   # phoenix-ctl.sh 项目名自动解析锚
# BUG-183 核验：容器实际用的镜像必须等于包内镜像——不等即说明没换镜像（旧行为会静默跳过）
for PAIR in nginx:phoenix-frontend backend:phoenix-backend; do
  SVC="${PAIR%%:*}"; IMG="${PAIR##*:}"
  RUN_ID=$(docker inspect --format '{{.Image}}' "${PROJECT}-${SVC}-1" 2>/dev/null || true)
  WANT_ID=$(docker image inspect --format '{{.Id}}' "${IMG}:${VERSION}" 2>/dev/null || true)
  if [ -n "$RUN_ID" ] && [ -n "$WANT_ID" ] && [ "$RUN_ID" != "$WANT_ID" ]; then
    phx_log WARN "容器 ${PROJECT}-${SVC}-1 仍在用旧镜像（run=${RUN_ID:0:12} / want=${WANT_ID:0:12}）——请查日志确认 compose up 是否真跑了"
  else
    phx_log INFO "镜像一致性 OK: ${PROJECT}-${SVC}-1 ← ${IMG}:${VERSION}"
  fi
done

phx_step 7 $TOTAL "等待 migrator 完成 + backend healthy（${TIMEOUT}s 上限，5s 轮询——L-08 确定性等待）" && {
  # 竞态修复（演练四实证）：backend 不依赖 migrator 完成，Spring 起动可能快过迁移脚本——
  # 只等 backend healthy 会让 verify 撞上半迁移库（台账0行/表缺）。两个 migrator exited(0) 也是放行条件。
  i=0
  while [ $i -lt "$TIMEOUT" ]; do
    ST=$(docker inspect --format '{{.State.Health.Status}}' "${PROJECT}-backend-1" 2>/dev/null || echo missing)
    M1=$(docker inspect --format '{{.State.ExitCode}}' "${PROJECT}-migrator-1" 2>/dev/null || echo running)
    M2=$(docker inspect --format '{{.State.ExitCode}}' "${PROJECT}-migrator-post-1" 2>/dev/null || echo running)
    if [ "$ST" = "healthy" ] && [ "$M1" = "0" ] && [ "$M2" = "0" ]; then break; fi
    i=$((i+5)); sleep 5
    # 静默等待最长 300s 会让人以为卡死（BUG-146）：每轮把实况透出（写屏幕 + 进日志）
    phx_log INFO "  等待中 ${i}s/${TIMEOUT}s：backend=$ST migrator=$M1 migrator-post=$M2"
  done
  [ "$ST" = "healthy" ] || phx_fail 7 $TOTAL "backend 未在 ${TIMEOUT}s 内 healthy（当前=${ST}；docker logs ${PROJECT}-backend-1 看详情）"
  { [ "$M1" = "0" ] && [ "$M2" = "0" ]; } || phx_fail 7 $TOTAL "migrator 未正常完成（migrator=$M1 migrator-post=${M2}；docker logs ${PROJECT}-migrator-1 看详情）"
  phx_step_mark 7
}

phx_step 8 $TOTAL "verify 全断言（失败=安装失败，Q2 决议）" && {
  PORT=$(port_of_env)
  ( cd "$PAYLOAD/docker" && PHOENIX_HTTP_PORT="$PORT" PHOENIX_COMPOSE_PROJECT="$PROJECT" PHOENIX_FRESH=1 sh scripts/verify.sh ) >>"$PHX_LOG_FILE" 2>&1 \
    || phx_fail 8 $TOTAL "verify 存在失败断言（详见日志，检索 PASS/FAIL）"
  phx_step_mark 8
}

phx_step 9 $TOTAL "收据卡" && {
  PORT=$(port_of_env)
  PWD_LINE="见 docker/.env 的 PG_PASSWORD"
  if [ -f "$PAYLOAD/.phoenix-pgpassword" ]; then PWD_LINE="$(cat "$PAYLOAD/.phoenix-pgpassword")（仅此一次，已存 docker/.env）"; rm -f "$PAYLOAD/.phoenix-pgpassword"; fi
  phx_receipt "$PAYLOAD/RECEIPT" "安装成功" \
    "版本" "$VERSION" \
    "架构" "$PKGARCH" \
    "访问地址" "http://localhost:$PORT" \
    "管理端账号" "admin / 123456（首登立即改密）" \
    "库密码" "$PWD_LINE" \
    "数据目录" "docker 卷 ${PROJECT}_*（/var/lib/docker/volumes/）" \
    "重启语义" "机器重启后自动复活（docker 开机自启 + compose restart:unless-stopped）；宿主休眠/挂起仅冻结进程，唤醒即继续，不重建容器" \
    "日志" "$PHX_LOG_FILE" >/dev/null
  cat "$PAYLOAD/RECEIPT"
  phx_log INFO "下一步: ①浏览器打开上方地址并改密 ②模型管理配置真实 API key ③日常运维: docker/scripts/phoenix-ctl.sh start|stop|restart|status|logs|verify"
  phx_step_mark 9
}
phx_log INFO "安装完成: $PROJECT @ http://localhost:$(port_of_env)"
