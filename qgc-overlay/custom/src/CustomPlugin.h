#pragma once

#include "QGCCorePlugin.h"
#include "QGCPalette.h"

class QQmlApplicationEngine;

class CustomPlugin : public QGCCorePlugin
{
    Q_OBJECT

public:
    explicit CustomPlugin(QObject *parent = nullptr);
    ~CustomPlugin() override = default;

    static QGCCorePlugin *instance();

    // QGCCorePlugin overrides
    void init() final;
    void cleanup() final;
    QQmlApplicationEngine *createQmlApplicationEngine(QObject *parent) final;
    void paletteOverride(const QString &colorName, QGCPalette::PaletteColorInfo_t &colorInfo) final;
};
