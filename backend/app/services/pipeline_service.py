import json
import re
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.shell_safety import (
    ShellSafetyError,
    assert_docker_container_name,
    assert_docker_image_ref,
    assert_git_ref,
    build_docker_backup_command,
    build_docker_pull_command,
    build_docker_rm_command,
    build_docker_rollback_command,
    build_docker_run_command,
    parse_docker_env_arg,
    parse_docker_volume_arg,
    parse_network_mode,
    parse_port_mapping,
    split_docker_extra_args,
    validate_script_context,
    validate_user_pipeline_script,
)

from app.core.crypto import decrypt_secret

from app.models import App, AppEnv, Credential, Host, ImageRegistry, PipelineRun, Project
from app.services.app_env_service import resolve_env_hosts
from app.services.git_service import mask_repo_url, resolve_authenticated_repo_url
from app.services.build_runner_service import (
    build_script_context,
    detect_platform,
    git_sync_local,
    parse_script_sections,
    render_script,
    resolve_git_workspace,
    project_workspace_key,
    run_build_script,
    run_build_script_in_container,
    script_env,
)
from app.services.registry_service import RegistryServiceError, registry_service
from app.services.pipeline_run_control import clear_run_cancelled, is_run_cancelled
from app.services.pipeline_artifact_service import finalize_docker_run, finalize_git_run
from app.services.ssh_tunnel import run_remote_command
from app.services.k8s_service import (
    deploy_env as k8s_deploy_env,
    ensure_docker_registry_secret,
    get_deployment_status,
    rollback_env as k8s_rollback_env,
)

PipelineCallback = Callable[[str, dict], None]

DOCKER_STEPS = ["pull", "backup", "start", "rollback"]
GIT_STEPS = ["prepare", "fetch", "script"]
K8S_STEPS = ["deploy"]


def _deploy_type(env: AppEnv) -> str:
    return (getattr(env, "deploy_type", None) or "docker").strip().lower()


def _publish_target(env: AppEnv) -> str:
    return (getattr(env, "publish_target", None) or "remote").strip().lower()


def _build_port_args(env: AppEnv) -> list[str]:
    args: list[str] = []
    if env.port_mappings and env.port_mappings.strip():
        for part in re.split(r"[\s,;]+", env.port_mappings.strip()):
            part = part.strip()
            if not part:
                continue
            args.extend(parse_port_mapping(part))
    elif env.container_port:
        args.extend(parse_port_mapping(str(env.container_port)))
    return args


def _build_network_args(env: AppEnv) -> list[str]:
    mode = (env.network_mode or "").strip()
    if not mode:
        return []
    return parse_network_mode(mode)


def _build_run_options(env: AppEnv) -> list[str]:
    args: list[str] = []
    args.extend(_build_port_args(env))
    args.extend(_build_network_args(env))
    for key, val in (env.env_vars or {}).items():
        args.extend(parse_docker_env_arg(str(key), str(val)))
    for vol in env.volumes or []:
        if isinstance(vol, dict):
            args.extend(parse_docker_volume_arg(str(vol.get("source") or ""), str(vol.get("target") or "")))
    args.extend(split_docker_extra_args((env.container_args or "").strip()))
    return args


def _format_build_id(run: PipelineRun) -> str:
    if getattr(run, "build_number", None):
        return str(run.build_number)
    legacy = (getattr(run, "build_id", None) or "").strip()
    return legacy or str(run.id)


def _format_remote_hosts(hosts: list[tuple[Host, dict | None]]) -> str:
    return ",".join(f"{h.name}:{h.hostname}:{h.port}" for h, _ in hosts)


def _apply_docker_config(base: list[str], cfg: dict | None) -> list[str]:
    if not cfg:
        return list(base)
    options = list(base)

    host_network = (cfg.get("network") or "").strip()
    if host_network:
        filtered: list[str] = []
        i = 0
        while i < len(options):
            if options[i] == "--network" and i + 1 < len(options):
                i += 2
                continue
            filtered.append(options[i])
            i += 1
        options = filtered
        options.extend(parse_network_mode(host_network))

    for key, value in (cfg.get("env") or {}).items():
        options.extend(parse_docker_env_arg(str(key), str(value)))

    for vol in cfg.get("volumes") or []:
        if isinstance(vol, dict):
            options.extend(
                parse_docker_volume_arg(
                    str(vol.get("source") or ""), str(vol.get("target") or "")
                )
            )
        elif isinstance(vol, str) and ":" in vol:
            source, target = vol.split(":", 1)
            options.extend(parse_docker_volume_arg(source, target))

    for port in cfg.get("ports") or []:
        options.extend(parse_port_mapping(str(port)))

    extra = (cfg.get("args") or "").strip()
    if extra:
        options.extend(split_docker_extra_args(extra))

    return options


def _build_host_run_options(host: Host, base_options: list[str], env: AppEnv, binding_config: dict | None = None) -> list[str]:
    options = list(base_options)
    if binding_config:
        options = _apply_docker_config(options, binding_config)
    docker_cfg = (host.meta or {}).get("docker") or {}
    if docker_cfg:
        options = _apply_docker_config(options, docker_cfg)
    return options


class PipelineService:
    def _resolve_run_context(
        self, db: Session, run: PipelineRun
    ) -> tuple[App, AppEnv, list[tuple[Host, dict | None]], ImageRegistry | None, str] | None:
        app = db.query(App).filter(App.id == run.app_id).first()
        env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
        if not app or not env:
            return None

        reg = (
            db.query(ImageRegistry).filter(ImageRegistry.id == env.registry_id).first()
            if env.registry_id
            else None
        )
        if _deploy_type(env) == "docker":
            if env.image_repo:
                if not reg and not registry_service._image_repo_has_registry_host(env.image_repo):
                    return None
                image = registry_service.docker_image_ref(reg, env.image_repo, run.image_tag)
            else:
                image = run.image_tag
        else:
            image = run.image_tag

        if _deploy_type(env) == "git" and _publish_target(env) == "local":
            return app, env, [], reg, image

        hosts = resolve_env_hosts(db, env)
        if not hosts:
            return None
        return app, env, hosts, reg, image

    def run_pipeline(
        self,
        db: Session,
        run: PipelineRun,
        on_event: PipelineCallback | None = None,
    ) -> PipelineRun:
        app = db.query(App).filter(App.id == run.app_id).first()
        env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
        if not app or not env:
            return self._fail(db, run, "应用或环境不存在", on_event)

        if _deploy_type(env) == "git":
            return self._run_git_pipeline(db, run, app, env, on_event)

        if _deploy_type(env) == "k8s":
            return self._run_k8s_pipeline(db, run, app, env, on_event)

        ctx = self._resolve_run_context(db, run)
        if not ctx:
            if env.image_repo and not env.registry_id:
                if not registry_service._image_repo_has_registry_host(env.image_repo):
                    return self._fail(
                        db,
                        run,
                        "环境未配置镜像仓库，镜像地址缺少仓库域名（将误拉取 Docker Hub）",
                        on_event,
                    )
            return self._fail(db, run, "环境未绑定任何宿主机", on_event)

        _app, _env, hosts, reg, image = ctx
        try:
            assert_docker_container_name(app.name)
            assert_docker_image_ref(image)
            run_argv = _build_run_options(env)
        except ShellSafetyError as exc:
            return self._fail(db, run, str(exc), on_event)
        return self._run_docker_pipeline(db, run, app, env, hosts, reg, image, run_argv, on_event)

    def _run_docker_pipeline(
        self,
        db: Session,
        run: PipelineRun,
        app: App,
        env: AppEnv,
        hosts: list[tuple[Host, dict | None]],
        reg: ImageRegistry | None,
        image: str,
        run_argv: list[str],
        on_event: PipelineCallback | None,
    ) -> PipelineRun:
        try:
            self._set_step(db, run, "pull", on_event)
            for host, binding_config in hosts:
                if reg:
                    try:
                        results = registry_service.docker_login_remote_hosts(db, [host], reg)
                    except RegistryServiceError as exc:
                        raise RuntimeError(str(exc)) from exc
                    _target, code, out, err = results[0]
                    self._append_log(db, run, f"[{host.name}] docker login:\n{out}{err}", on_event)
                    if code != 0:
                        raise RuntimeError(f"Docker login failed on {host.name}: {err or out}")
                pull_cmd = build_docker_pull_command(image)
                code, out, err = run_remote_command(db, host, pull_cmd)
                self._append_log(db, run, f"[{host.name}] pull {image}:\n{out}{err}", on_event)
                if code != 0:
                    raise RuntimeError(f"Pull failed on {host.name}: {err}")

            self._set_step(db, run, "backup", on_event)
            for host, _binding_config in hosts:
                backup_cmd = build_docker_backup_command(app.name)
                _, out, err = run_remote_command(db, host, backup_cmd)
                self._append_log(db, run, f"[{host.name}] backup:\n{out}{err}", on_event)

            self._set_step(db, run, "start", on_event)
            for host, binding_config in hosts:
                rm_cmd = build_docker_rm_command(app.name)
                host_run_argv = _build_host_run_options(host, run_argv, env, binding_config)
                start_cmd = f"{rm_cmd}; {build_docker_run_command(app.name, image, host_run_argv)}"
                code, out, err = run_remote_command(db, host, start_cmd)
                self._append_log(db, run, f"[{host.name}] start:\n{out}{err}", on_event)
                if code != 0:
                    raise RuntimeError(f"Start failed on {host.name}: {err}")

            run.status = "success"
            run.current_step = "start"
            run.finished_at = datetime.now(timezone.utc)
            finalize_docker_run(run, image)
            db.commit()
            self._append_log(
                db,
                run,
                "发布完成。旧容器已保留为 *_backup，可手动回滚；确认无误后下次发布会自动替换。",
                on_event,
            )
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run
        except Exception as exc:
            self._append_log(db, run, f"ERROR: {exc}", on_event)
            self._rollback(db, run, app.name, hosts, on_event)
            run.status = "failed"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run

    def _run_git_pipeline(
        self,
        db: Session,
        run: PipelineRun,
        app: App,
        env: AppEnv,
        on_event: PipelineCallback | None,
    ) -> PipelineRun:
        repo_url = (env.git_repo_url or "").strip()
        ref = (run.image_tag or "").strip()
        ref_type = (run.git_ref_type or "branch").strip().lower()
        publish_target = _publish_target(env)
        auth_repo_url = resolve_authenticated_repo_url(db, repo_url, getattr(env, "git_registry_id", None))
        safe_repo_url = mask_repo_url(auth_repo_url)

        if not repo_url:
            return self._fail(db, run, "Git 任务未配置仓库地址", on_event)
        if not ref:
            return self._fail(db, run, "未指定 Git Tag 或分支", on_event)
        if ref_type not in ("tag", "branch"):
            return self._fail(db, run, "Git 引用类型无效", on_event)
        try:
            assert_git_ref(ref)
            assert_docker_container_name(app.name)
        except ShellSafetyError as exc:
            return self._fail(db, run, str(exc), on_event)

        build_id = _format_build_id(run)
        if not run.build_id:
            run.build_id = build_id
        build_number = str(getattr(run, "build_number", None) or build_id)
        run.publish_target = publish_target
        db.commit()

        hosts: list[tuple[Host, dict | None]] = []
        if publish_target == "remote":
            hosts = resolve_env_hosts(db, env)
            if not hosts:
                return self._fail(db, run, "远程发布需绑定 CMDB 子目录或宿主机", on_event)

        project = db.query(Project).filter(Project.id == app.project_id).first()
        project_code = (project.code if project else "") or ""
        workspace_key = project_workspace_key(project_code, app.project_id)
        local_workdir = resolve_git_workspace(
            env.git_workdir, workspace_key, app.name, env.env_name, build_id
        )
        remote_hosts = _format_remote_hosts(hosts)
        build_container_image = (getattr(env, "build_container_image", None) or "").strip()

        ctx_map = build_script_context(
            build_id=build_id,
            build_number=build_number,
            project_code=project_code,
            app_name=app.name,
            env_name=env.env_name,
            ref=ref,
            ref_type=ref_type,
            workdir=str(local_workdir),
            repo_url=repo_url,
            publish_target=publish_target,
            remote_hosts=remote_hosts,
            build_container_image=build_container_image,
        )
        ctx_map["{repo_url}"] = repo_url
        env_vars = script_env(ctx_map)

        reg: ImageRegistry | None = None
        if env.registry_id:
            reg = db.query(ImageRegistry).filter(ImageRegistry.id == env.registry_id).first()
            if reg:
                try:
                    ctx_map.update(registry_service.script_context_placeholders(reg))
                    env_vars.update(registry_service.script_env_vars(reg))
                except RegistryServiceError as exc:
                    return self._fail(db, run, str(exc), on_event)

        try:
            clear_run_cancelled(run.id)
            log_line = self._line_logger(db, run, on_event)
            ws_label = app.name

            self._set_step(db, run, "prepare", on_event)
            plat = detect_platform()
            self._append_log_line(db, run, f"Running on workspace: {local_workdir}", on_event)
            self._append_log_line(db, run, f"Building on {plat['os']} / {plat['arch']}", on_event)
            if getattr(env, "git_registry_id", None):
                self._append_log_line(db, run, f"Git repository: {safe_repo_url} (credential attached)", on_event)
            if env.registry_id and env_vars.get("REGISTRY_HOST"):
                self._append_log_line(db, run, f"Registry: {env_vars['REGISTRY_HOST']}", on_event)
            self._append_log_line(
                db,
                run,
                f"Script vars: ref={env_vars.get('ref')} tag={env_vars.get('tag')} "
                f"BUILD_ID={env_vars.get('BUILD_ID')} IMAGE_TAG={env_vars.get('IMAGE_TAG')}",
                on_event,
            )
            merged_env = env_vars

            self._set_step(db, run, "fetch", on_event)
            self._append_log_line(db, run, f"Checking out {ref_type} {ref}", on_event)
            code, out, err = git_sync_local(
                auth_repo_url,
                local_workdir,
                ref,
                ref_type,
                on_line=log_line,
                log_repo_url=safe_repo_url,
            )
            if code != 0:
                raise RuntimeError(f"Git 同步失败: {err or out}")

            script = (getattr(env, "build_script", None) or "").strip()
            if not script:
                raise RuntimeError("未配置脚本")
            try:
                validate_user_pipeline_script(script, label="编译/发布脚本", required=True)
                validate_script_context(ctx_map)
            except ShellSafetyError as exc:
                raise RuntimeError(str(exc)) from exc
            rendered = render_script(script, ctx_map)
            sections = parse_script_sections(rendered)
            if not sections:
                raise RuntimeError("脚本内容为空")

            executed_any = False
            remote_registry_logged_in = False
            for step_key, label, body in sections:
                body = body.strip()
                if not body:
                    self._append_log_line(db, run, f"WARNING: [{label}] 无命令，已跳过", on_event)
                    continue
                executed_any = True
                self._set_step(db, run, step_key, on_event)
                self._append_log_line(db, run, f"========== [{label}] ==========", on_event)
                if (
                    step_key == "publish"
                    and publish_target == "remote"
                    and hosts
                    and reg
                    and not remote_registry_logged_in
                ):
                    self._append_log_line(db, run, "远程主机登录镜像仓库…", on_event)
                    try:
                        login_results = registry_service.docker_login_remote_hosts(db, [h for h, _ in hosts], reg)
                    except RegistryServiceError as exc:
                        raise RuntimeError(str(exc)) from exc
                    for target, code, out, err in login_results:
                        self._append_log_line(
                            db,
                            run,
                            f"[{target.name}] docker login:\n{out}{err}".rstrip(),
                            on_event,
                        )
                        if code != 0:
                            raise RuntimeError(
                                f"远程主机 {target.name} docker login 失败: {(err or out).strip()}"
                            )
                    remote_registry_logged_in = True
                use_container = bool(build_container_image and step_key == "compile")
                if use_container:
                    self._append_log_line(
                        db,
                        run,
                        f"Run in compile container: {build_container_image}",
                        on_event,
                    )
                elif step_key == "compile" and not build_container_image:
                    self._append_log_line(
                        db,
                        run,
                        "WARNING: 未配置编译镜像，#编译 段在 Worker 内执行",
                        on_event,
                    )
                if use_container:
                    code, out, err = run_build_script_in_container(
                        build_container_image,
                        body,
                        cwd=local_workdir,
                        env=merged_env,
                        on_line=log_line,
                        workspace_label=ws_label,
                        run_id=run.id,
                    )
                else:
                    code, out, err = run_build_script(
                        body,
                        cwd=local_workdir,
                        env=merged_env,
                        on_line=log_line,
                        workspace_label=ws_label,
                        run_id=run.id,
                    )
                if code == 130 or is_run_cancelled(run.id):
                    raise RuntimeError("任务已取消")
                if code == 0:
                    self._append_log_line(db, run, f"Finished: [{label}] SUCCESS", on_event)
                else:
                    self._append_log_line(db, run, f"Finished: [{label}] FAILURE (exit {code})", on_event)
                    detail = (err or out or "无输出").strip()
                    raise RuntimeError(f"{label}失败 (exit {code}): {detail}")

            if not executed_any:
                raise RuntimeError("脚本未包含可执行命令，请检查 #编译 / #发布 分段内容")

            run.status = "success"
            run.current_step = sections[-1][0]
            run.finished_at = datetime.now(timezone.utc)
            finalize_git_run(db, run, env, local_workdir, merged_env)
            db.commit()
            clear_run_cancelled(run.id)
            self._append_log(db, run, f"Git 任务完成 · Build #{build_number}", on_event)
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run
        except Exception as exc:
            db.refresh(run)
            if is_run_cancelled(run.id):
                self._append_log(db, run, "编译进程已终止", on_event)
                if run.status not in ("success", "failed", "rolled_back", "rejected"):
                    run.status = "failed"
                    run.finished_at = datetime.now(timezone.utc)
                    db.commit()
            else:
                self._append_log(db, run, f"ERROR: {exc}", on_event)
                run.status = "failed"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
            clear_run_cancelled(run.id)
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run

    def _run_k8s_pipeline(
        self,
        db: Session,
        run: PipelineRun,
        app: App,
        env: AppEnv,
        on_event: PipelineCallback | None,
    ) -> PipelineRun:
        try:
            self._set_step(db, run, "deploy", on_event)

            # resolve kubeconfig credential
            kubeconfig_path = None
            kubeconfig_context = getattr(env, "kubeconfig_context", None) or None
            kubeconfig_id = getattr(env, "kubeconfig_id", None)
            if kubeconfig_id:
                cred = db.query(Credential).filter(Credential.id == kubeconfig_id).first()
                if cred and cred.encrypted_private_key:
                    kubeconfig_path = decrypt_secret(cred.encrypted_private_key)

            # resolve image pull secret from registry credentials
            registry_id = getattr(env, "registry_id", None)
            if registry_id:
                reg = db.query(ImageRegistry).filter(ImageRegistry.id == registry_id).first()
                if reg and reg.username and reg.encrypted_payload:
                    try:
                        raw_payload = decrypt_secret(reg.encrypted_payload)
                        try:
                            auth_data = json.loads(raw_payload)
                        except json.JSONDecodeError:
                            auth_data = {"password": raw_payload}
                        password = auth_data.get("password", raw_payload) or ""
                        secret_name = getattr(env, "image_pull_secret_name", None) or f"regcred-{reg.id}"
                        ns = env.k8s_namespace or "default"
                        ensure_docker_registry_secret(
                            kubeconfig_path, kubeconfig_context,
                            namespace=ns,
                            secret_name=secret_name,
                            registry_url=reg.registry_url or "",
                            username=reg.username or "",
                            password=password,
                        )
                        env.image_pull_secret_name = secret_name
                    except Exception as exc:
                        self._append_log(db, run, f"WARN: 无法自动创建镜像拉取 Secret: {exc}", on_event)

            self._append_log(db, run, f"K8s 部署开始: namespace={env.k8s_namespace or 'default'}, "
                              f"策略={env.k8s_strategy or 'rolling'}, 副本={env.k8s_replicas or 1}", on_event)

            # execute kubectl apply
            k8s_deploy_env(env, kubeconfig_path, kubeconfig_context)

            # check rollout status
            status = get_deployment_status(env, kubeconfig_path, kubeconfig_context)
            self._append_log(db, run, f"K8s 部署状态: {status.get('status')}\n{status.get('detail', '')}", on_event)

            if status.get("status") == "error":
                raise RuntimeError(f"K8s 部署失败: {status.get('detail')}")

            run.status = "success"
            run.current_step = "deploy"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            self._append_log(db, run, "K8s 部署完成", on_event)
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run
        except Exception as exc:
            self._append_log(db, run, f"ERROR: {exc}", on_event)
            run.status = "failed"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run

    def manual_rollback(
        self,
        db: Session,
        run: PipelineRun,
        on_event: PipelineCallback | None = None,
    ) -> PipelineRun:
        deploy_type = (getattr(run, "deploy_type", None) or "docker").strip().lower()
        if deploy_type == "git":
            return self._fail(db, run, "Git 发布暂不支持自动回滚，请重新发布上一版本", on_event)
        if deploy_type == "k8s":
            app = db.query(App).filter(App.id == run.app_id).first()
            env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
            if not app or not env:
                return self._fail(db, run, "应用或环境不存在，无法回滚", on_event)
            self._append_log(db, run, "K8s 回滚开始——执行 rollout undo", on_event)
            kubeconfig_path = None
            kubeconfig_context = getattr(env, "kubeconfig_context", None) or None
            kubeconfig_id = getattr(env, "kubeconfig_id", None)
            if kubeconfig_id:
                cred = db.query(Credential).filter(Credential.id == kubeconfig_id).first()
                if cred and cred.encrypted_private_key:
                    kubeconfig_path = decrypt_secret(cred.encrypted_private_key)
            k8s_rollback_env(env, kubeconfig_path, kubeconfig_context)
            run.status = "rolled_back"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            self._append_log(db, run, "K8s 回滚完成", on_event)
            self._notify_pipeline_finished(db, run)
            self._emit(on_event, "finished", self._snapshot(run))
            return run
        ctx = self._resolve_run_context(db, run)
        if not ctx:
            return self._fail(db, run, "应用或环境不存在，无法回滚", on_event)
        app, _env, hosts, _, _image = ctx
        self._append_log(db, run, "手动回滚开始", on_event)
        self._rollback(db, run, app.name, hosts, on_event)
        run.status = "rolled_back"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        self._append_log(db, run, "手动回滚完成", on_event)
        self._notify_pipeline_finished(db, run)
        self._emit(on_event, "finished", self._snapshot(run))
        return run

    def _rollback(
        self,
        db: Session,
        run: PipelineRun,
        app_name: str,
        hosts: list[tuple[Host, dict | None]],
        on_event: PipelineCallback | None,
    ) -> None:
        self._set_step(db, run, "rollback", on_event)
        try:
            assert_docker_container_name(app_name)
        except ShellSafetyError as exc:
            self._append_log(db, run, f"ERROR: {exc}", on_event)
            return
        for host, _binding_config in hosts:
            run_remote_command(db, host, build_docker_rm_command(app_name))
            _, out, err = run_remote_command(
                db,
                host,
                build_docker_rollback_command(app_name),
            )
            self._append_log(db, run, f"[{host.name}] rollback:\n{out}{err}", on_event)

    def _fail(self, db: Session, run: PipelineRun, msg: str, on_event: PipelineCallback | None) -> PipelineRun:
        run.status = "failed"
        run.logs = (run.logs or "") + f"\n{msg}"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        self._notify_pipeline_finished(db, run)
        self._emit(on_event, "finished", self._snapshot(run))
        return run

    def _notify_pipeline_finished(self, db: Session, run: PipelineRun) -> None:
        """创建 Pipeline 完成/失败的通知。"""
        from app.services.notification_service import create_notification
        from app.models import NotificationType, App, AppEnv

        app = db.query(App).filter(App.id == run.app_id).first()
        env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
        scope = f"{app.name}/{env.env_name}" if app and env else f"#{run.id}"
        tag = run.image_tag or ""

        if run.status == "success":
            ntype = NotificationType.PIPELINE_SUCCESS
            title = f"发布成功: {scope}"
        elif run.status == "failed":
            ntype = NotificationType.PIPELINE_FAILED
            title = f"发布失败: {scope}"
        else:
            return
        create_notification(
            db,
            user_id=run.triggered_by,
            type=ntype,
            title=title,
            content=f"tag={tag}" if tag else None,
            resource_type="pipeline_run",
            resource_id=run.id,
        )

    def _set_step(self, db: Session, run: PipelineRun, step: str, on_event: PipelineCallback | None) -> None:
        run.status = "running"
        run.current_step = step
        db.commit()
        self._emit(on_event, "step", {"current_step": step, "status": run.status})

    def _append_log(self, db: Session, run: PipelineRun, text: str, on_event: PipelineCallback | None) -> None:
        run.logs = (run.logs or "") + f"\n{text}"
        db.commit()
        self._emit(on_event, "log", {"logs": run.logs})

    def _append_log_line(self, db: Session, run: PipelineRun, line: str, on_event: PipelineCallback | None) -> None:
        if not line:
            return
        if run.logs:
            run.logs += "\n" + line
        else:
            run.logs = line
        db.commit()
        self._emit(on_event, "log", {"logs": run.logs})

    def _line_logger(self, db: Session, run: PipelineRun, on_event: PipelineCallback | None):
        def log_line(line: str) -> None:
            self._append_log_line(db, run, line, on_event)
        return log_line

    def _snapshot(self, run: PipelineRun) -> dict:
        return {
            "id": run.id,
            "status": run.status,
            "current_step": run.current_step,
            "logs": run.logs or "",
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "build_id": getattr(run, "build_id", None),
            "build_number": getattr(run, "build_number", None),
        }

    def _emit(self, on_event: PipelineCallback | None, event: str, data: dict) -> None:
        if on_event:
            on_event(event, data)


_ACTIVE_RUN_STATUSES = ("pending", "running", "queued", "pending_approval")


def get_pipeline_run_retention_limit(db: Session) -> int:
    from app.services.system_settings_service import get_cached

    try:
        limit = int(get_cached("pipeline_run_retention", db) or 0)
    except (TypeError, ValueError):
        limit = 0
    return max(0, limit)


def prune_pipeline_runs(db: Session, app_env_id: int) -> int:
    """每个任务环境保留最近 N 条发布记录，超出则删除最早且已结束的历史。"""
    limit = get_pipeline_run_retention_limit(db)
    if limit <= 0:
        return 0

    total = db.query(PipelineRun).filter(PipelineRun.app_env_id == app_env_id).count()
    excess = total - limit
    if excess <= 0:
        return 0

    to_delete = [
        row.id
        for row in (
            db.query(PipelineRun.id)
            .filter(
                PipelineRun.app_env_id == app_env_id,
                ~PipelineRun.status.in_(_ACTIVE_RUN_STATUSES),
            )
            .order_by(PipelineRun.id.asc())
            .limit(excess)
            .all()
        )
    ]
    if not to_delete:
        return 0

    db.query(PipelineRun).filter(PipelineRun.id.in_(to_delete)).delete(synchronize_session=False)
    return len(to_delete)


def prune_all_pipeline_runs(db: Session) -> int:
    """按全局保留条数清理所有任务环境的发布记录。"""
    if get_pipeline_run_retention_limit(db) <= 0:
        return 0
    env_ids = [
        row[0]
        for row in db.query(PipelineRun.app_env_id).distinct().all()
    ]
    deleted = 0
    for env_id in env_ids:
        deleted += prune_pipeline_runs(db, env_id)
    return deleted


pipeline_service = PipelineService()
