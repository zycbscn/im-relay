@echo off
REM 以 NSSM 安装 Agent 为 Windows 服务（需管理员）
REM 下载 nssm 后把 nssm.exe 放到 PATH 或改成本地路径

set NSSM=nssm.exe
set ROOT=D:\projects\im-relay
set AGENT_PY=%ROOT%\agent\.venv\Scripts\python.exe

%NSSM% install IMRelayAgent "%AGENT_PY%" "-m agent.main --config config.yaml"
%NSSM% set IMRelayAgent AppDirectory "%ROOT%\agent"
%NSSM% set IMRelayAgent AppStdout "%ROOT%\agent\data\agent.out.log"
%NSSM% set IMRelayAgent AppStderr "%ROOT%\agent\data\agent.err.log"
%NSSM% set IMRelayAgent Start SERVICE_AUTO_START
%NSSM% start IMRelayAgent