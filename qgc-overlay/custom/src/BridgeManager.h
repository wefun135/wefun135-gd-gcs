#pragma once

#include <QtCore/QObject>
#include <QtCore/QProcess>
#include <QtCore/QString>
#include <QtCore/QTimer>

class BridgeManager : public QObject
{
    Q_OBJECT

    Q_PROPERTY(bool running               READ running               NOTIFY runningChanged)
    Q_PROPERTY(bool switchingSsid         READ switchingSsid         NOTIFY switchingSsidChanged)
    Q_PROPERTY(bool scanning              READ scanning              NOTIFY scanningChanged)
    Q_PROPERTY(bool autoMode              READ autoMode              NOTIFY autoModeChanged)
    Q_PROPERTY(int activeDroneIndex       READ activeDroneIndex      NOTIFY activeDroneIndexChanged)
    Q_PROPERTY(int targetDroneIndex       READ targetDroneIndex      NOTIFY targetDroneIndexChanged)
    Q_PROPERTY(bool connectWarningVisible READ connectWarningVisible NOTIFY connectWarningVisibleChanged)
    Q_PROPERTY(QString lastStatusMessage  READ lastStatusMessage     NOTIFY lastStatusMessageChanged)
    Q_PROPERTY(QString bridgePath         READ bridgePath            CONSTANT)
    Q_PROPERTY(QString fcHost             READ fcHost                CONSTANT)
    Q_PROPERTY(int localPort              READ localPort             CONSTANT)

public:
    explicit BridgeManager(QObject *parent = nullptr);
    ~BridgeManager() override;

    static BridgeManager *instance();

    bool running() const { return _running; }
    bool switchingSsid() const { return _switchingSsid; }
    bool scanning() const { return _scanning; }
    bool autoMode() const { return _autoMode; }
    int activeDroneIndex() const { return _activeDroneIndex; }
    int targetDroneIndex() const { return _targetDroneIndex; }
    bool connectWarningVisible() const { return _connectWarningVisible; }
    QString lastStatusMessage() const { return _lastStatusMessage; }
    QString bridgePath() const { return _bridgeScript; }
    QString fcHost() const { return _fcHost; }
    int localPort() const { return _localPort; }

    Q_INVOKABLE int portForDrone(int droneNumber) const;
    Q_INVOKABLE int droneForPort(int port) const;
    Q_INVOKABLE void startBridge();
    Q_INVOKABLE void stopBridge();
    Q_INVOKABLE void restartBridge();
    Q_INVOKABLE void autoConnectDrone();
    Q_INVOKABLE void connectDrone(int droneNumber);
    Q_INVOKABLE void connectLink(int port);
    Q_INVOKABLE void cancelConnect();
    Q_INVOKABLE void markUserDisconnect();
    Q_INVOKABLE void disconnectDatalink();
    Q_INVOKABLE void dismissConnectWarning();
    Q_INVOKABLE void shutdown();

signals:
    void runningChanged(bool running);
    void switchingSsidChanged(bool switching);
    void scanningChanged(bool scanning);
    void autoModeChanged(bool autoMode);
    void activeDroneIndexChanged(int index);
    void targetDroneIndexChanged(int index);
    void connectWarningVisibleChanged(bool visible);
    void lastStatusMessageChanged(const QString &message);

private slots:
    void _processStarted();
    void _processReadyRead();
    void _processFinished(int exitCode, QProcess::ExitStatus exitStatus);
    void _processError(QProcess::ProcessError error);
    void _ssidProcessFinished(int exitCode, QProcess::ExitStatus exitStatus);
    void _ssidProcessError(QProcess::ProcessError error);
    void _ssidSwitchTimeout();
    void _killTimeout();
    void _restartTimerTimeout();

private:
    QString _resolveBridgeDir() const;
    QString _resolveBridgeExecutable(const QString &bridgeDir) const;
    int _readLocalPort(const QString &bridgeDir) const;
    QString _readFcHost(const QString &bridgeDir) const;
    void _launchBridgeWithArgs(const QStringList &extraArgs);
    void _handleStdoutLine(const QString &line);
    void _setRunning(bool value);
    void _setSwitchingSsid(bool value);
    void _setScanning(bool value);
    void _setAutoMode(bool value);
    void _setActiveDroneIndex(int index);
    void _setTargetDroneIndex(int index);
    void _setConnectWarningVisible(bool value);
    void _setStatusMessage(const QString &msg);
    void _log(const QString &msg) const;

    static constexpr int kGracefulStopMsecs      = 3000;
    static constexpr int kCrashRestartDelayMsecs = 2000;
    static constexpr int kCrashCountResetMsecs   = 30000;
    static constexpr int kMaxCrashRestarts       = 3;
    static constexpr int kSsidSwitchTimeoutMsecs = 25000;

    QString _bridgeDir;
    QString _bridgeScript;
    QString _fcHost = QStringLiteral("192.168.50.35");
    int _localPort = 14555;

    QProcess *_process = nullptr;
    QProcess *_ssidProcess = nullptr;
    QTimer _killTimer;
    QTimer _restartTimer;
    QTimer _crashResetTimer;
    QTimer _ssidTimeoutTimer;

    bool _running = false;
    bool _switchingSsid = false;
    bool _scanning = false;
    bool _autoMode = true;
    int _activeDroneIndex = 0;
    int _targetDroneIndex = 0;
    bool _connectWarningVisible = false;
    bool _stopping = false;
    bool _shuttingDown = false;
    int _crashCount = 0;
    int _pendingPort = 0;
    bool _pendingRestartAfterStop = false;
    QStringList _pendingBridgeArgs;
    QByteArray _stdoutBuffer;
    QString _lastStatusMessage;
};
