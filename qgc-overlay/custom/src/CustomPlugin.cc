#include "CustomPlugin.h"
#include "BridgeManager.h"
#include "SettingsManager.h"
#include "VideoSettings.h"

#include <QtCore/QApplicationStatic>
#include <QtCore/QCoreApplication>
#include <QtCore/QSettings>
#include <QtGui/QColor>
#include <QtQml/QQmlApplicationEngine>
#include <QtQml/QQmlContext>

Q_APPLICATION_STATIC(CustomPlugin, _customPluginInstance);

CustomPlugin::CustomPlugin(QObject *parent)
    : QGCCorePlugin(parent)
{
}

QGCCorePlugin *CustomPlugin::instance()
{
    return _customPluginInstance();
}

void CustomPlugin::init()
{
    QGCCorePlugin::init();
}

void CustomPlugin::cleanup()
{
    BridgeManager::instance()->shutdown();
    QGCCorePlugin::cleanup();
}

QQmlApplicationEngine *CustomPlugin::createQmlApplicationEngine(QObject *parent)
{
    QQmlApplicationEngine *const qmlEngine = QGCCorePlugin::createQmlApplicationEngine(parent);
    qmlEngine->rootContext()->setContextProperty(QStringLiteral("bridgeManager"), BridgeManager::instance());
    const QStringList args = QCoreApplication::arguments();
    if (!qEnvironmentVariableIsSet("GDGCS_NO_BRIDGE")
        && !args.contains(QStringLiteral("--no-bridge"))
        && !args.contains(QStringLiteral("--simple-boot-test"))) {
        // Clear stale persisted RTSP URL so cold-start never shows previous drone's video
        // before MAVLink/bridge locks onto the active drone and pushes VIDEO_STREAM_INFORMATION.
        if (VideoSettings *const videoSettings = SettingsManager::instance()->videoSettings()) {
            videoSettings->rtspUrl()->setRawValue(QString());
        }
        QSettings settings;
        settings.beginGroup(QStringLiteral("Video"));
        settings.remove(QStringLiteral("rtspUrl"));
        settings.endGroup();
        settings.sync();
        BridgeManager::instance()->startBridge();
    }
    return qmlEngine;
}

void CustomPlugin::paletteOverride(const QString &colorName, QGCPalette::PaletteColorInfo_t &colorInfo)
{
    auto setColors = [&colorInfo](const char *darkEnabled,
                                  const char *darkDisabled,
                                  const char *lightEnabled,
                                  const char *lightDisabled) {
        colorInfo[QGCPalette::Dark][QGCPalette::ColorGroupEnabled]   = QColor(darkEnabled);
        colorInfo[QGCPalette::Dark][QGCPalette::ColorGroupDisabled]  = QColor(darkDisabled);
        colorInfo[QGCPalette::Light][QGCPalette::ColorGroupEnabled]  = QColor(lightEnabled);
        colorInfo[QGCPalette::Light][QGCPalette::ColorGroupDisabled] = QColor(lightDisabled);
    };

    // === GD-GCS Brand Palette (copied from GIS-GCS form factor) ===
    // Primary Blue: #003A8C | Active Blue: #1E64C8 | Sky Accent: #4D94FF
    if (colorName == QStringLiteral("window")) {
        setColors("#181B20", "#14171B", "#F4F6F9", "#E8ECF1");
    } else if (colorName == QStringLiteral("windowShade")) {
        setColors("#22262E", "#1C2026", "#E6EAF0", "#DCE1E8");
    } else if (colorName == QStringLiteral("windowShadeDark")) {
        setColors("#121418", "#0E1013", "#D5DCE6", "#CBD3DF");
    } else if (colorName == QStringLiteral("text")) {
        setColors("#F2F4F8", "#7A828E", "#1A1D22", "#8A929E");
    } else if (colorName == QStringLiteral("button")) {
        setColors("#2C323D", "#22262E", "#FFFFFF", "#EAEFF5");
    } else if (colorName == QStringLiteral("buttonText")) {
        setColors("#F2F4F8", "#7A828E", "#1A1D22", "#8A929E");
    } else if (colorName == QStringLiteral("buttonHighlight")) {
        setColors("#1E64C8", "#163B70", "#003A8C", "#6B8AB8");
    } else if (colorName == QStringLiteral("buttonHighlightText")) {
        setColors("#FFFFFF", "#A8B5C8", "#FFFFFF", "#DCE4F0");
    } else if (colorName == QStringLiteral("primaryButton")) {
        setColors("#003A8C", "#162E52", "#003A8C", "#6B8AB8");
    } else if (colorName == QStringLiteral("primaryButtonText")) {
        setColors("#FFFFFF", "#9AA8BE", "#FFFFFF", "#DCE4F0");
    } else if (colorName == QStringLiteral("brandingBlue")) {
        setColors("#003A8C", "#002B68", "#003A8C", "#4D73A8");
    } else if (colorName == QStringLiteral("brandingPurple")) {
        setColors("#1E64C8", "#163B70", "#003A8C", "#4D73A8");
    } else if (colorName == QStringLiteral("colorGreen")) {
        setColors("#2ECC71", "#1E7E46", "#1E8449", "#7BB895");
    } else if (colorName == QStringLiteral("colorOrange")) {
        setColors("#F39C12", "#8E5C0B", "#D68910", "#C9A163");
    } else if (colorName == QStringLiteral("colorRed")) {
        setColors("#E74C3C", "#8A2D24", "#C0392B", "#B8756E");
    }
}
