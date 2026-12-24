#include "BridgeManager.h"
#include "SettingsManager.h"
#include "VideoSettings.h"

#include <QtCore/QApplicationStatic>
#include <QtCore/QCoreApplication>
#include <QtCore/QDir>
#include <QtCore/QFile>
#include <QtCore/QFileInfo>
#include <QtCore/QJsonArray>
#include <QtCore/QJsonDocument>
#include <QtCore/QJsonObject>
#include <QtCore/QLoggingCategory>
#include <QtCore/QSettings>

namespace {
void clearPersistedRtspUrl()
{
    if (VideoSettings *const videoSettings = SettingsManager::instance()->videoSettings()) {
        videoSettings->rtspUrl()->setRawValue(QString());
    }
    QSettings settings;
    settings.beginGroup(QStringLiteral("Video"));
    settings.remove(QStringLiteral("rtspUrl"));
    settings.endGroup();
    settings.sync();
}
} // namespace

Q_LOGGING_CATEGORY(BridgeManagerLog, "gdgcs.bridge")
Q_APPLICATION_STATIC(BridgeManager, _bridgeManagerInstance);

BridgeManager::BridgeManager(QObject *parent)
    : QObject(parent)
{
    _bridgeDir = _resolveBridgeDir();
    _bridgeScript = _resolveBridgeExecutable(_bridgeDir);
    _localPort = _readLocalPort(_bridgeDir);
    _fcHost = _readFcHost(_bridgeDir);

    _killTimer.setSingleShot(true);
    _restartTimer.setSingleShot(true);
    _crashResetTimer.setSingleShot(true);
    _ssidTimeoutTimer.setSingleShot(true);

    connect(&_killTimer, &QTimer::timeout, this, &BridgeManager::_killTimeout);
    connect(&_restartTimer, &QTimer::timeout, this, &BridgeManager::_restartTimerTimeout);
    connect(&_crashResetTimer, &QTimer::timeout, this, [this]() {
        _crashCount = 0;
    });
    connect(&_ssidTimeoutTimer, &QTimer::timeout, this, &BridgeManager::_ssidSwitchTimeout);

    if (_bridgeScript.isEmpty()) {
        _setStatusMessage(QStringLiteral("브릿지 없음"));
        _log(QStringLiteral("bridge 실행 스크립트를 찾을 수 없습니다."));
    } else {
        _setStatusMessage(QStringLiteral("대기중"));
        _log(QStringLiteral("bridge 경로: %1 (FC=%2:1472~1474, UDP:%3)")
                 .arg(_bridgeScript, _fcHost)
                 .arg(_localPort));
    }
}

BridgeManager::~BridgeManager()
{
    shutdown();
}

BridgeManager *BridgeManager::instance()
{
    return _bridgeManagerInstance();
}

int BridgeManager::portForDrone(int droneNumber) const
{
    switch (droneNumber) {
    case 1: return 1472;
    case 2: return 1473;
    case 3: return 1474;
    default: return 0;
    }
}

int BridgeManager::droneForPort(int port) const
{
    switch (port) {
    case 1472: return 1;
    case 1473: return 2;
    case 1474: return 3;
    default: return 0;
    }
}

bool BridgeManager::isDroneConnected(int droneNumber) const
{
    if (droneNumber >= 1 && droneNumber <= 3) {
        return _droneConnected[droneNumber - 1];
    }
    return false;
}

QString BridgeManager::_resolveBridgeDir() const
{
    const QString appDir = QCoreApplication::applicationDirPath();
    const QStringList candidates = {
#ifdef Q_OS_MACOS
        QDir(appDir).filePath(QStringLiteral("../Resources/bridge")),
#endif
        QDir(appDir).filePath(QStringLiteral("bridge")),
        QDir(appDir).filePath(QStringLiteral("../../../../../bridge")),
        QStringLiteral("/Users/wonkim/Documents/06_개발_프로젝트_및_코드/2026-12/gd-gcs/bridge"),
    };

    for (const QString &cand : candidates) {
        const QString clean = QDir::cleanPath(cand);
        if (QFileInfo::exists(QDir(clean).filePath(QStringLiteral("bridge.exe")))
            || QFileInfo::exists(QDir(clean).filePath(QStringLiteral("run_bridge.sh")))
            || QFileInfo::exists(QDir(clean).filePath(QStringLiteral("bridge.py")))) {
            return clean;
        }
    }
    return QString();
}

QString BridgeManager::_resolveBridgeExecutable(const QString &bridgeDir) const
{
    if (bridgeDir.isEmpty()) {
        return QString();
    }
#ifdef Q_OS_WIN
    const QString exe = QDir(bridgeDir).filePath(QStringLiteral("bridge.exe"));
    if (QFileInfo::exists(exe)) {
        return exe;
    }
    const QString py = QDir(bridgeDir).filePath(QStringLiteral("bridge.py"));
    if (QFileInfo::exists(py)) {
        return py;
    }
#else
    const QString sh = QDir(bridgeDir).filePath(QStringLiteral("run_bridge.sh"));
    if (QFileInfo(sh).isExecutable()) {
        return sh;
    }
    const QString py = QDir(bridgeDir).filePath(QStringLiteral("bridge.py"));
    if (QFileInfo::exists(py)) {
        return py;
    }
#endif
    return QString();
}

int BridgeManager::_readLocalPort(const QString &bridgeDir) const
{
    if (bridgeDir.isEmpty()) {
        return 14555;
    }
    QFile f(QDir(bridgeDir).filePath(QStringLiteral("config.json")));
    if (!f.open(QIODevice::ReadOnly)) {
        return 14555;
    }
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isObject()) {
        return 14555;
    }
    const int p = doc.object().value(QStringLiteral("local_port")).toInt(14555);
    return (p > 0 && p < 65536) ? p : 14555;
}

QString BridgeManager::_readFcHost(const QString &bridgeDir) const
{
    if (bridgeDir.isEmpty()) {
        return QStringLiteral("192.168.50.35");
    }
    QFile f(QDir(bridgeDir).filePath(QStringLiteral("config.json")));
    if (!f.open(QIODevice::ReadOnly)) {
        return QStringLiteral("192.168.50.35");
    }
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isObject()) {
        return QStringLiteral("192.168.50.35");
    }
    const QJsonArray cands = doc.object().value(QStringLiteral("fc_mode_link")).toObject().value(QStringLiteral("candidates")).toArray();
    if (!cands.isEmpty()) {
        const QString first = cands.first().toString();
        const int colon = first.lastIndexOf(QLatin1Char(':'));
        if (colon > 0) {
            return first.left(colon);
        }
    }
    return QStringLiteral("192.168.50.35");
}

void BridgeManager::_launchBridgeWithArgs(const QStringList &extraArgs)
{
    if (_shuttingDown) {
        return;
    }
    if (_bridgeScript.isEmpty()) {
        _bridgeDir = _resolveBridgeDir();
        _bridgeScript = _resolveBridgeExecutable(_bridgeDir);
        _localPort = _readLocalPort(_bridgeDir);
        _fcHost = _readFcHost(_bridgeDir);
    }
    if (_bridgeScript.isEmpty()) {
        _setStatusMessage(QStringLiteral("bridge 없음"));
        _log(QStringLiteral("bridge 스크립트를 찾을 수 없어 시작하지 못했습니다."));
        return;
    }

    if (_process && _process->state() != QProcess::NotRunning) {
        _pendingRestartAfterStop = true;
        _pendingBridgeArgs = extraArgs;
        stopBridge();
        return;
    }

    _stopping = false;
    _pendingRestartAfterStop = false;
    _stdoutBuffer.clear();
    _restartTimer.stop();
    _setConnectWarningVisible(false);

    if (!_process) {
        _process = new QProcess(this);
        _process->setProcessChannelMode(QProcess::MergedChannels);
        connect(_process, &QProcess::started, this, &BridgeManager::_processStarted);
        connect(_process, &QProcess::readyReadStandardOutput, this, &BridgeManager::_processReadyRead);
        connect(_process, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, &BridgeManager::_processFinished);
        connect(_process, &QProcess::errorOccurred, this, &BridgeManager::_processError);
    }

    QStringList args = { QStringLiteral("--stop-on-stdin-eof") };
    args.append(extraArgs);

    _process->setWorkingDirectory(_bridgeDir);
    if (_bridgeScript.endsWith(QStringLiteral(".py"))) {
        _process->setProgram(QStringLiteral("python3"));
        _process->setArguments(QStringList{ QStringLiteral("-u"), _bridgeScript } + args);
    } else {
        _process->setProgram(_bridgeScript);
        _process->setArguments(args);
    }

    _log(QStringLiteral("bridge 시작: %1 %2").arg(_bridgeScript, args.join(QLatin1Char(' '))));
    _process->start(QIODevice::ReadWrite);
}

void BridgeManager::startBridge()
{
    if (_process && _process->state() != QProcess::NotRunning) {
        _log(QStringLiteral("bridge가 이미 실행 중입니다."));
        return;
    }
    _setMultiMode(false);
    _setAutoMode(true);
    _setTargetDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setScanning(true);
    _setStatusMessage(QStringLiteral("자동 탐색중..."));
    _launchBridgeWithArgs({});
}

void BridgeManager::stopBridge()
{
    _restartTimer.stop();
    _crashResetTimer.stop();
    if (!_process || _process->state() == QProcess::NotRunning) {
        _setRunning(false);
        _setScanning(false);
        _setActiveDroneIndex(0);
        _clearAllDrones();
        if (!_pendingRestartAfterStop) {
            _setStatusMessage(QStringLiteral("중지됨"));
        }
        return;
    }

    _stopping = true;
    _setStatusMessage(QStringLiteral("전환중..."));
    _log(QStringLiteral("bridge 안전 종료 요청 (stdin EOF)"));
    _process->closeWriteChannel();
    _killTimer.start(kGracefulStopMsecs);
}

void BridgeManager::restartBridge()
{
    _crashCount = 0;
    QStringList extraArgs;
    if (_multiMode) {
        extraArgs << QStringLiteral("--multi");
    } else if (!_autoMode && _targetDroneIndex > 0) {
        extraArgs << QStringLiteral("--fc") << QStringLiteral("%1:%2").arg(_fcHost).arg(portForDrone(_targetDroneIndex));
    }
    _setScanning(true);
    _setActiveDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setStatusMessage(_multiMode
                          ? QStringLiteral("3기 동시 탐색중...")
                          : (_autoMode ? QStringLiteral("자동 탐색중...") : QStringLiteral("%1호기 연결중...").arg(_targetDroneIndex)));
    _launchBridgeWithArgs(extraArgs);
}

void BridgeManager::autoConnectDrone()
{
    cancelConnect();
    clearPersistedRtspUrl();
    _crashCount = 0;
    _pendingPort = 0;
    _setMultiMode(false);
    _setAutoMode(true);
    _setTargetDroneIndex(0);
    _setActiveDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setScanning(true);
    _setConnectWarningVisible(false);
    _setStatusMessage(QStringLiteral("자동 탐색중 (1~3호기)"));
    _log(QStringLiteral("자동 탐색 모드 시작 (%1:1472~1474)").arg(_fcHost));
    _launchBridgeWithArgs({});
}

void BridgeManager::connectAllDrones()
{
    cancelConnect();
    clearPersistedRtspUrl();
    _crashCount = 0;
    _pendingPort = 0;
    _setAutoMode(false);
    _setMultiMode(true);
    _setTargetDroneIndex(0);
    _setActiveDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setScanning(true);
    _setConnectWarningVisible(false);
    _setStatusMessage(QStringLiteral("동시 연결 대기중 (0/3)"));
    _log(QStringLiteral("3기 동시 연결 모드 시작 (%1:1472, 1473, 1474)").arg(_fcHost));
    _launchBridgeWithArgs({ QStringLiteral("--multi") });
}

void BridgeManager::connectDrone(int droneNumber)
{
    const int port = portForDrone(droneNumber);
    if (port == 0) {
        _log(QStringLiteral("잘못된 기체 번호: %1").arg(droneNumber));
        return;
    }
    _setMultiMode(false);
    _setAutoMode(false);
    _setTargetDroneIndex(droneNumber);
    connectLink(port);
}

void BridgeManager::connectLink(int port)
{
    if (_shuttingDown || _bridgeScript.isEmpty()) {
        return;
    }
    if (_switchingSsid) {
        _log(QStringLiteral("기존 SSID 전환을 중단하고 새 링크(%1)로 전환합니다.").arg(port));
        _ssidTimeoutTimer.stop();
        if (_ssidProcess && _ssidProcess->state() != QProcess::NotRunning) {
            _ssidProcess->kill();
            _ssidProcess->waitForFinished(500);
        }
        _setSwitchingSsid(false);
    }

    const int droneNo = droneForPort(port);
    clearPersistedRtspUrl();
    _pendingPort = port;
    _crashCount = 0;
    _setMultiMode(false);
    if (droneNo > 0) {
        _setAutoMode(false);
        _setTargetDroneIndex(droneNo);
    }
    _setActiveDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setConnectWarningVisible(false);
    _setSwitchingSsid(true);
    _setScanning(true);
    _setStatusMessage(droneNo > 0
                          ? QStringLiteral("%1호기 전환중...").arg(droneNo)
                          : QStringLiteral("링크 전환중 (%1)...").arg(port));

    if (!_ssidProcess) {
        _ssidProcess = new QProcess(this);
        _ssidProcess->setProcessChannelMode(QProcess::MergedChannels);
        connect(_ssidProcess, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, &BridgeManager::_ssidProcessFinished);
        connect(_ssidProcess, &QProcess::errorOccurred, this, &BridgeManager::_ssidProcessError);
    }

    const QString endpoint = QStringLiteral("%1:%2").arg(_fcHost).arg(port);
    const QStringList args = { QStringLiteral("--set-ssid-port"), endpoint, QStringLiteral("--wait"), QStringLiteral("15") };
    _ssidProcess->setWorkingDirectory(_bridgeDir);
    if (_bridgeScript.endsWith(QStringLiteral(".py"))) {
        _ssidProcess->setProgram(QStringLiteral("python3"));
        _ssidProcess->setArguments(QStringList{ QStringLiteral("-u"), _bridgeScript } + args);
    } else {
        _ssidProcess->setProgram(_bridgeScript);
        _ssidProcess->setArguments(args);
    }
    _log(QStringLiteral("기체 전환 요청: %1 (%2)").arg(droneNo > 0 ? QStringLiteral("%1호기").arg(droneNo) : endpoint, endpoint));
    _ssidTimeoutTimer.start(kSsidSwitchTimeoutMsecs);
    _ssidProcess->start();
}

void BridgeManager::cancelConnect()
{
    _ssidTimeoutTimer.stop();
    if (_ssidProcess && _ssidProcess->state() != QProcess::NotRunning) {
        _ssidProcess->kill();
    }
    _setSwitchingSsid(false);
    if (!_running) {
        _setScanning(false);
        _setStatusMessage(QStringLiteral("대기중"));
    } else if (_multiMode) {
        _setStatusMessage(QStringLiteral("동시 연결 (%1/3)").arg(connectedDroneCount()));
    } else if (_activeDroneIndex > 0) {
        _setScanning(false);
        _setStatusMessage(QStringLiteral("%1호기 연결됨").arg(_activeDroneIndex));
    } else {
        _setStatusMessage(_autoMode ? QStringLiteral("자동 탐색중...") : QStringLiteral("연결 대기중"));
    }
}

void BridgeManager::markUserDisconnect()
{
    _log(QStringLiteral("사용자 수동 연결 해제"));
    disconnectDatalink();
}

void BridgeManager::disconnectDatalink()
{
    if (_bridgeScript.isEmpty()) {
        return;
    }
    _setActiveDroneIndex(0);
    _clearAllDrones();
    _setSysidConflict(false);
    _setScanning(false);
    _setStatusMessage(QStringLiteral("무선 해제중..."));
    _log(QStringLiteral("데이터링크 무선 연결 해제 요청"));
    auto *proc = new QProcess(this);
    proc->setWorkingDirectory(_bridgeDir);
    connect(proc, QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished), this, [this, proc](int code, QProcess::ExitStatus) {
        _log(QStringLiteral("데이터링크 해제 완료 (rc=%1)").arg(code));
        _setStatusMessage(QStringLiteral("연결 해제됨"));
        proc->deleteLater();
    });
    const QStringList args = { QStringLiteral("--disconnect-datalink") };
    if (_bridgeScript.endsWith(QStringLiteral(".py"))) {
        proc->start(QStringLiteral("python3"), QStringList{ QStringLiteral("-u"), _bridgeScript } + args);
    } else {
        proc->start(_bridgeScript, args);
    }
}

void BridgeManager::dismissConnectWarning()
{
    _setConnectWarningVisible(false);
}

void BridgeManager::shutdown()
{
    if (_shuttingDown) {
        return;
    }
    _shuttingDown = true;
    _pendingRestartAfterStop = false;
    _restartTimer.stop();
    _crashResetTimer.stop();
    _killTimer.stop();
    _ssidTimeoutTimer.stop();

    if (_ssidProcess && _ssidProcess->state() != QProcess::NotRunning) {
        _ssidProcess->kill();
        _ssidProcess->waitForFinished(1000);
    }
    if (_process && _process->state() != QProcess::NotRunning) {
        _stopping = true;
        _process->closeWriteChannel();
        if (!_process->waitForFinished(2500)) {
            _process->terminate();
            if (!_process->waitForFinished(1000)) {
                _process->kill();
                _process->waitForFinished(500);
            }
        }
    }
    _setRunning(false);
    _setScanning(false);
    _setActiveDroneIndex(0);
    _clearAllDrones();
}

void BridgeManager::_processStarted()
{
    _setRunning(true);
    _setScanning(true);
    _crashResetTimer.start(kCrashCountResetMsecs);
    if (_multiMode) {
        _setStatusMessage(QStringLiteral("동시 연결 대기중 (0/3)"));
    } else if (_activeDroneIndex == 0) {
        _setStatusMessage(_autoMode ? QStringLiteral("자동 탐색중...") : QStringLiteral("%1호기 대기중...").arg(_targetDroneIndex));
    }
    _log(QStringLiteral("bridge 실행됨 (PID=%1)").arg(_process ? _process->processId() : -1));
}

void BridgeManager::_processReadyRead()
{
    if (!_process) {
        return;
    }
    _stdoutBuffer.append(_process->readAllStandardOutput());
    while (true) {
        const int nl = _stdoutBuffer.indexOf('\n');
        if (nl < 0) {
            break;
        }
        const QString line = QString::fromUtf8(_stdoutBuffer.left(nl)).trimmed();
        _stdoutBuffer.remove(0, nl + 1);
        if (!line.isEmpty()) {
            _handleStdoutLine(line);
        }
    }
}

void BridgeManager::_handleStdoutLine(const QString &line)
{
    static const QString peerUpPrefix = QStringLiteral("__GD_FC_PEER_UP__:");
    static const QString peerDownPrefix = QStringLiteral("__GD_FC_PEER_DOWN__:");
    static const QString lockedPrefix = QStringLiteral("__GD_FC_LOCKED__:");
    static const QString conflictPrefix = QStringLiteral("__GD_SYSID_CONFLICT__:");

    if (line.startsWith(peerUpPrefix)) {
        const QString rest = line.mid(peerUpPrefix.size()).trimmed();
        const QStringList parts = rest.split(QLatin1Char(':'));
        if (parts.size() >= 2) {
            const int port = parts[1].toInt();
            const int droneNo = droneForPort(port);
            if (droneNo > 0) {
                _setDroneConnected(droneNo, true);
                if (_activeDroneIndex == 0) {
                    _setActiveDroneIndex(droneNo);
                }
            }
            _setScanning(connectedDroneCount() < 3);
            _setStatusMessage(QStringLiteral("동시 연결 (%1/3)").arg(connectedDroneCount()));
            _log(QStringLiteral("동시 연결: %1호기 온라인 (%2)").arg(droneNo).arg(rest));
        }
    } else if (line.startsWith(peerDownPrefix)) {
        const QString rest = line.mid(peerDownPrefix.size()).trimmed();
        const int colon = rest.lastIndexOf(QLatin1Char(':'));
        if (colon > 0) {
            const int port = rest.mid(colon + 1).toInt();
            const int droneNo = droneForPort(port);
            if (droneNo > 0) {
                _setDroneConnected(droneNo, false);
            }
            _setScanning(true);
            _setStatusMessage(QStringLiteral("동시 연결 (%1/3)").arg(connectedDroneCount()));
            _log(QStringLiteral("동시 연결: %1호기 응답 끊김 (%2)").arg(droneNo).arg(rest));
        }
    } else if (line.startsWith(lockedPrefix)) {
        const QString addr = line.mid(lockedPrefix.size()).trimmed();
        const int colon = addr.lastIndexOf(QLatin1Char(':'));
        if (colon > 0) {
            const int port = addr.mid(colon + 1).toInt();
            const int droneNo = droneForPort(port);
            if (!_multiMode) {
                _clearAllDrones();
                if (droneNo > 0) {
                    _setDroneConnected(droneNo, true);
                }
                _setScanning(false);
                _setStatusMessage(droneNo > 0
                                      ? QStringLiteral("%1호기 연결됨").arg(droneNo)
                                      : QStringLiteral("연결됨 (%1)").arg(port));
            }
            _setActiveDroneIndex(droneNo);
            _log(QStringLiteral("FC 확정: %1 (%2호기)").arg(addr).arg(droneNo));
        }
    } else if (line == QStringLiteral("__GD_FC_LOST__")) {
        _setActiveDroneIndex(0);
        if (!_multiMode) {
            _clearAllDrones();
        }
        _setScanning(true);
        _setStatusMessage(_multiMode
                              ? QStringLiteral("동시 연결 대기중 (0/3)")
                              : (_autoMode ? QStringLiteral("자동 탐색중...") : QStringLiteral("%1호기 재연결중...").arg(_targetDroneIndex)));
        _log(QStringLiteral("FC 응답 끊김 -- 재탐색 시작"));
    } else if (line.startsWith(conflictPrefix)) {
        _setSysidConflict(true);
        _log(QStringLiteral("SYSID 중복 경고: %1").arg(line.mid(conflictPrefix.size())));
    } else if (line == QStringLiteral("__GD_SYSID_OK__")) {
        _setSysidConflict(false);
    }
}

void BridgeManager::_processFinished(int exitCode, QProcess::ExitStatus exitStatus)
{
    _killTimer.stop();
    _crashResetTimer.stop();
    _setRunning(false);

    if (_pendingRestartAfterStop && !_shuttingDown) {
        _stopping = false;
        _pendingRestartAfterStop = false;
        const QStringList nextArgs = _pendingBridgeArgs;
        _pendingBridgeArgs.clear();
        _launchBridgeWithArgs(nextArgs);
        return;
    }

    if (_stopping || _shuttingDown) {
        _stopping = false;
        _setScanning(false);
        _setActiveDroneIndex(0);
        _clearAllDrones();
        _setStatusMessage(QStringLiteral("중지됨"));
        _log(QStringLiteral("bridge 정상 종료 (code=%1)").arg(exitCode));
        return;
    }

    if (exitCode == 98) {
        _setScanning(false);
        _setConnectWarningVisible(true);
        _setStatusMessage(QStringLiteral("포트 충돌 (:%1)").arg(_localPort));
        _log(QStringLiteral("UDP 포트 %1을(를) 다른 프로그램이 사용 중이라 bridge를 실행하지 않았습니다.").arg(_localPort));
        return;
    }

    _crashCount++;
    _log(QStringLiteral("bridge 비정상 종료 (code=%1, status=%2, count=%3)")
             .arg(exitCode)
             .arg(static_cast<int>(exitStatus))
             .arg(_crashCount));

    if (_crashCount <= kMaxCrashRestarts) {
        _setStatusMessage(QStringLiteral("재시작중 (%1/%2)...").arg(_crashCount).arg(kMaxCrashRestarts));
        _restartTimer.start(kCrashRestartDelayMsecs);
    } else {
        _setScanning(false);
        _setConnectWarningVisible(true);
        _setStatusMessage(QStringLiteral("오류 (bridge.log 확인)"));
        _log(QStringLiteral("bridge가 반복해서 종료되어 다시 실행하지 않습니다. bridge.log를 확인하세요."));
    }
}

void BridgeManager::_processError(QProcess::ProcessError error)
{
    _log(QStringLiteral("bridge 프로세스 오류: %1 (%2)")
             .arg(static_cast<int>(error))
             .arg(_process ? _process->errorString() : QString()));
    if (!_process || _process->state() == QProcess::NotRunning) {
        _setRunning(false);
        _setScanning(false);
        _setStatusMessage(QStringLiteral("실행 실패"));
    }
}

void BridgeManager::_ssidProcessFinished(int exitCode, QProcess::ExitStatus)
{
    _ssidTimeoutTimer.stop();
    _setSwitchingSsid(false);
    const int droneNo = droneForPort(_pendingPort);
    if (exitCode == 0 || exitCode == 20) {
        const QString endpoint = QStringLiteral("%1:%2").arg(_fcHost).arg(_pendingPort);
        _setScanning(true);
        _setStatusMessage(droneNo > 0
                              ? (exitCode == 20
                                     ? QStringLiteral("%1호기 직결 대기중...").arg(droneNo)
                                     : QStringLiteral("%1호기 연결중...").arg(droneNo))
                              : QStringLiteral("연결중 (%1)...").arg(_pendingPort));
        _launchBridgeWithArgs({ QStringLiteral("--fc"), endpoint });
    } else {
        _setScanning(false);
        _setConnectWarningVisible(true);
        _setStatusMessage(droneNo > 0
                              ? QStringLiteral("%1호기 무선 실패").arg(droneNo)
                              : QStringLiteral("무선 연결 실패"));
        _log(QStringLiteral("포트 %1 무선 연결 실패 (rc=%2)").arg(_pendingPort).arg(exitCode));
    }
}

void BridgeManager::_ssidProcessError(QProcess::ProcessError error)
{
    _ssidTimeoutTimer.stop();
    _setSwitchingSsid(false);
    _setScanning(false);
    _setConnectWarningVisible(true);
    _setStatusMessage(QStringLiteral("무선 전환 오류"));
    _log(QStringLiteral("SSID 전환 프로세스 오류: %1").arg(static_cast<int>(error)));
}

void BridgeManager::_ssidSwitchTimeout()
{
    if (_ssidProcess && _ssidProcess->state() != QProcess::NotRunning) {
        _ssidProcess->kill();
    }
    _setSwitchingSsid(false);
    _setScanning(false);
    _setConnectWarningVisible(true);
    _setStatusMessage(QStringLiteral("무선 전환 시간초과"));
}

void BridgeManager::_killTimeout()
{
    if (_process && _process->state() != QProcess::NotRunning) {
        _log(QStringLiteral("bridge 강제 종료 (terminate)"));
        _process->terminate();
    }
}

void BridgeManager::_restartTimerTimeout()
{
    if (!_shuttingDown && !_stopping) {
        QStringList extraArgs;
        if (_multiMode) {
            extraArgs << QStringLiteral("--multi");
        } else if (!_autoMode && _targetDroneIndex > 0) {
            extraArgs << QStringLiteral("--fc") << QStringLiteral("%1:%2").arg(_fcHost).arg(portForDrone(_targetDroneIndex));
        }
        _launchBridgeWithArgs(extraArgs);
    }
}

void BridgeManager::_setRunning(bool value)
{
    if (_running != value) {
        _running = value;
        emit runningChanged(_running);
    }
}

void BridgeManager::_setSwitchingSsid(bool value)
{
    if (_switchingSsid != value) {
        _switchingSsid = value;
        emit switchingSsidChanged(_switchingSsid);
    }
}

void BridgeManager::_setScanning(bool value)
{
    if (_scanning != value) {
        _scanning = value;
        emit scanningChanged(_scanning);
    }
}

void BridgeManager::_setAutoMode(bool value)
{
    if (_autoMode != value) {
        _autoMode = value;
        emit autoModeChanged(_autoMode);
    }
}

void BridgeManager::_setMultiMode(bool value)
{
    if (_multiMode != value) {
        _multiMode = value;
        emit multiModeChanged(_multiMode);
    }
}

void BridgeManager::_setActiveDroneIndex(int index)
{
    if (_activeDroneIndex != index) {
        _activeDroneIndex = index;
        emit activeDroneIndexChanged(_activeDroneIndex);
    }
}

void BridgeManager::_setTargetDroneIndex(int index)
{
    if (_targetDroneIndex != index) {
        _targetDroneIndex = index;
        emit targetDroneIndexChanged(_targetDroneIndex);
    }
}

void BridgeManager::_setDroneConnected(int droneNumber, bool connected)
{
    if (droneNumber < 1 || droneNumber > 3) {
        return;
    }
    const int idx = droneNumber - 1;
    if (_droneConnected[idx] != connected) {
        _droneConnected[idx] = connected;
        emit droneConnectionsChanged();
    }
}

void BridgeManager::_clearAllDrones()
{
    bool changed = false;
    for (int i = 0; i < 3; ++i) {
        if (_droneConnected[i]) {
            _droneConnected[i] = false;
            changed = true;
        }
    }
    if (changed) {
        emit droneConnectionsChanged();
    }
}

void BridgeManager::_setSysidConflict(bool conflict)
{
    if (_sysidConflict != conflict) {
        _sysidConflict = conflict;
        emit sysidConflictChanged(_sysidConflict);
    }
}

void BridgeManager::_setConnectWarningVisible(bool value)
{
    if (_connectWarningVisible != value) {
        _connectWarningVisible = value;
        emit connectWarningVisibleChanged(_connectWarningVisible);
    }
}

void BridgeManager::_setStatusMessage(const QString &msg)
{
    if (_lastStatusMessage != msg) {
        _lastStatusMessage = msg;
        emit lastStatusMessageChanged(_lastStatusMessage);
    }
}

void BridgeManager::_log(const QString &msg) const
{
    qCInfo(BridgeManagerLog).noquote() << msg;
}
