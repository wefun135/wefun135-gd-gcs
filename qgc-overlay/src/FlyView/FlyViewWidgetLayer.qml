import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

import QtLocation
import QtPositioning
import QtQuick.Window
import QtQml.Models

import QGroundControl
import QGroundControl.Controls
import QGroundControl.FlyView
import QGroundControl.FlightMap
import QGroundControl.Viewer3D

// This is the ui overlay layer for the widgets/tools for Fly View
Item {
    id: _root

    property var    parentToolInsets
    property var    totalToolInsets:        _totalToolInsets
    property var    mapControl
    property var    viewer3DCameraController

    property var    _activeVehicle:         QGroundControl.multiVehicleManager.activeVehicle
    property var    _planMasterController:  globals.planMasterControllerFlyView
    property var    _missionController:     _planMasterController.missionController
    property var    _geoFenceController:    _planMasterController.geoFenceController
    property var    _rallyPointController:  _planMasterController.rallyPointController
    property var    _guidedController:      globals.guidedControllerFlyView
    property real   _margins:               ScreenTools.defaultFontPixelWidth / 2
    property real   _toolsMargin:           ScreenTools.defaultFontPixelWidth * 0.75
    property rect   _centerViewport:        Qt.rect(0, 0, width, height)
    property real   _rightPanelWidth:       ScreenTools.defaultFontPixelWidth * 30
    property real   _layoutMargin:          ScreenTools.defaultFontPixelWidth * 0.75
    property bool   _layoutSpacing:         ScreenTools.defaultFontPixelWidth
    property bool   _showSingleVehicleUI:   true
    readonly property bool _videoFullScreen: !!(mapControl && mapControl.pipState && mapControl.pipState.state !== mapControl.pipState.fullState)

    QGCToolInsets {
        id:                     _totalToolInsets
        leftEdgeTopInset:       toolStrip.leftEdgeTopInset
        leftEdgeCenterInset:    toolStrip.leftEdgeCenterInset
        leftEdgeBottomInset:    virtualJoystickMultiTouch.visible ? virtualJoystickMultiTouch.leftEdgeBottomInset : parentToolInsets.leftEdgeBottomInset
        rightEdgeTopInset:      topRightPanel.rightEdgeTopInset
        rightEdgeCenterInset:   topRightPanel.rightEdgeCenterInset
        rightEdgeBottomInset:   bottomRightRowLayout.rightEdgeBottomInset
        topEdgeLeftInset:       toolStrip.topEdgeLeftInset
        topEdgeCenterInset:     mapScale.topEdgeCenterInset
        topEdgeRightInset:      topRightPanel.topEdgeRightInset
        bottomEdgeLeftInset:    virtualJoystickMultiTouch.visible ? virtualJoystickMultiTouch.bottomEdgeLeftInset : parentToolInsets.bottomEdgeLeftInset
        bottomEdgeCenterInset:  bottomRightRowLayout.bottomEdgeCenterInset
        bottomEdgeRightInset:   virtualJoystickMultiTouch.visible ? virtualJoystickMultiTouch.bottomEdgeRightInset : bottomRightRowLayout.bottomEdgeRightInset
    }

    FlyViewTopRightPanel {
        id:                     topRightPanel
        anchors.top:            parent.top
        anchors.right:          parent.right
        maximumHeight:          parent.height - (bottomRightRowLayout.height + _margins * 4)

        property real topEdgeRightInset:    height + _layoutMargin
        property real rightEdgeTopInset:    width + _layoutMargin
        property real rightEdgeCenterInset: rightEdgeTopInset
    }

    FlyViewTopRightColumnLayout {
        id:                 topRightColumnLayout
        anchors.top:        parent.top
        anchors.right:      parent.right
        spacing:            _layoutSpacing
        visible:           !topRightPanel.visible

        property real topEdgeRightInset:    childrenRect.height + _layoutMargin
        property real rightEdgeTopInset:    width + _layoutMargin
        property real rightEdgeCenterInset: rightEdgeTopInset
    }

    FlyViewBottomRightRowLayout {
        id:                 bottomRightRowLayout
        anchors.bottom:     parent.bottom
        anchors.right:      parent.right
        spacing:            _layoutSpacing

        property real bottomEdgeRightInset:     height + _layoutMargin
        property real bottomEdgeCenterInset:    bottomEdgeRightInset
        property real rightEdgeBottomInset:     width + _layoutMargin
    }

    //-- GD-GCS: Bottom-Right EKF Status & Vibration Monitor
    Rectangle {
        id:                     gisEkfVibPanel
        anchors.bottom:         bottomRightRowLayout.top
        anchors.bottomMargin:   _layoutSpacing
        anchors.right:          parent.right
        radius:                 6
        color:                  Qt.rgba(0.09, 0.11, 0.13, 0.88)
        border.color:           "#003A8C"
        border.width:           1
        implicitWidth:          gisEkfVibCol.implicitWidth + 16
        implicitHeight:         gisEkfVibCol.implicitHeight + 12

        property var  _vib:     _activeVehicle ? _activeVehicle.vibration : null
        property var  _ekf:     _activeVehicle ? _activeVehicle.estimatorStatus : null
        property real _vibX:    _vib && !isNaN(_vib.xAxis.rawValue) ? _vib.xAxis.rawValue : 0.0
        property real _vibY:    _vib && !isNaN(_vib.yAxis.rawValue) ? _vib.yAxis.rawValue : 0.0
        property real _vibZ:    _vib && !isNaN(_vib.zAxis.rawValue) ? _vib.zAxis.rawValue : 0.0
        property int  _clips:   _vib ? ((isNaN(_vib.clipCount1.rawValue) ? 0 : _vib.clipCount1.rawValue)
                                      + (isNaN(_vib.clipCount2.rawValue) ? 0 : _vib.clipCount2.rawValue)
                                      + (isNaN(_vib.clipCount3.rawValue) ? 0 : _vib.clipCount3.rawValue)) : 0
        property bool _ekfAtt:  _ekf ? Boolean(_ekf.goodAttitudeEstimate.rawValue) : false
        property bool _ekfVel:  _ekf ? Boolean(_ekf.goodHorizVelEstimate.rawValue) : false
        property bool _ekfPos:  _ekf ? Boolean(_ekf.goodHorizPosAbsEstimate.rawValue || _ekf.goodHorizPosRelEstimate.rawValue) : false
        property bool _ekfAlt:  _ekf ? Boolean(_ekf.goodVertPosAbsEstimate.rawValue) : false

        function vibColor(val) {
            if (!_activeVehicle) return "#9AA4B2"
            if (val >= 60) return "#E74C3C"
            if (val >= 30) return "#F39C12"
            return "#2ECC71"
        }

        Column {
            id:                 gisEkfVibCol
            anchors.centerIn:   parent
            spacing:            4

            // Row 1: EKF Status
            Row {
                spacing: 6
                QGCLabel {
                    text:               "EKF"
                    font.bold:          true
                    font.pointSize:     ScreenTools.smallFontPointSize
                    color:              "#4D94FF"
                    anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle {
                    radius: 3
                    color:  !_activeVehicle ? "#4A525E"
                            : (gisEkfVibPanel._ekfAtt && gisEkfVibPanel._ekfPos ? "#1E8449"
                            : (gisEkfVibPanel._ekfAtt ? "#D68910" : "#C0392B"))
                    implicitWidth:  ekfBadgeLabel.implicitWidth + 10
                    implicitHeight: ekfBadgeLabel.implicitHeight + 2
                    anchors.verticalCenter: parent.verticalCenter
                    QGCLabel {
                        id:             ekfBadgeLabel
                        anchors.centerIn: parent
                        text:           !_activeVehicle ? "대기중"
                                        : (gisEkfVibPanel._ekfAtt && gisEkfVibPanel._ekfPos ? "정상"
                                        : (gisEkfVibPanel._ekfAtt ? "주의" : "경고"))
                        font.bold:      true
                        font.pointSize: ScreenTools.smallFontPointSize * 0.9
                        color:          "#FFFFFF"
                    }
                }
                QGCLabel {
                    text:           "자세"
                    font.pointSize: ScreenTools.smallFontPointSize * 0.9
                    color:          !_activeVehicle ? "#7A828E" : (gisEkfVibPanel._ekfAtt ? "#2ECC71" : "#E74C3C")
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:           "속도"
                    font.pointSize: ScreenTools.smallFontPointSize * 0.9
                    color:          !_activeVehicle ? "#7A828E" : (gisEkfVibPanel._ekfVel ? "#2ECC71" : "#E74C3C")
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:           "위치"
                    font.pointSize: ScreenTools.smallFontPointSize * 0.9
                    color:          !_activeVehicle ? "#7A828E" : (gisEkfVibPanel._ekfPos ? "#2ECC71" : "#E74C3C")
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:           "고도"
                    font.pointSize: ScreenTools.smallFontPointSize * 0.9
                    color:          !_activeVehicle ? "#7A828E" : (gisEkfVibPanel._ekfAlt ? "#2ECC71" : "#E74C3C")
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            // Row 2: Vibration (X / Y / Z / Clip)
            Row {
                spacing: 6
                QGCLabel {
                    text:               "진동"
                    font.bold:          true
                    font.pointSize:     ScreenTools.smallFontPointSize
                    color:              "#4D94FF"
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:               "X " + gisEkfVibPanel._vibX.toFixed(1)
                    font.pointSize:     ScreenTools.smallFontPointSize * 0.95
                    color:              gisEkfVibPanel.vibColor(gisEkfVibPanel._vibX)
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:               "Y " + gisEkfVibPanel._vibY.toFixed(1)
                    font.pointSize:     ScreenTools.smallFontPointSize * 0.95
                    color:              gisEkfVibPanel.vibColor(gisEkfVibPanel._vibY)
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:               "Z " + gisEkfVibPanel._vibZ.toFixed(1)
                    font.pointSize:     ScreenTools.smallFontPointSize * 0.95
                    color:              gisEkfVibPanel.vibColor(gisEkfVibPanel._vibZ)
                    anchors.verticalCenter: parent.verticalCenter
                }
                QGCLabel {
                    text:               "Clip " + gisEkfVibPanel._clips
                    font.pointSize:     ScreenTools.smallFontPointSize * 0.9
                    color:              gisEkfVibPanel._clips > 0 ? "#F39C12" : "#9AA4B2"
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            // Row 3: ND401 Bridge Status & Quick Controls
            Row {
                spacing: 6
                visible: typeof bridgeManager !== "undefined" && bridgeManager !== null
                QGCLabel {
                    text:               "ND401"
                    font.bold:          true
                    font.pointSize:     ScreenTools.smallFontPointSize
                    color:              "#4D94FF"
                    anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle {
                    radius: 3
                    color:  (typeof bridgeManager !== "undefined" && bridgeManager && bridgeManager.running) ? "#1E8449"
                            : ((typeof bridgeManager !== "undefined" && bridgeManager && bridgeManager.switchingSsid) ? "#D68910" : "#4A525E")
                    implicitWidth:  bridgeBadgeLabel.implicitWidth + 10
                    implicitHeight: bridgeBadgeLabel.implicitHeight + 2
                    anchors.verticalCenter: parent.verticalCenter
                    QGCLabel {
                        id:             bridgeBadgeLabel
                        anchors.centerIn: parent
                        text:           (typeof bridgeManager !== "undefined" && bridgeManager) ? bridgeManager.lastStatusMessage : "대기중"
                        font.bold:      true
                        font.pointSize: ScreenTools.smallFontPointSize * 0.88
                        color:          "#FFFFFF"
                    }
                }
                Rectangle {
                    radius: 3
                    color:  "#003A8C"
                    border.color: "#4D94FF"
                    border.width: 1
                    implicitWidth:  restartBridgeLbl.implicitWidth + 10
                    implicitHeight: restartBridgeLbl.implicitHeight + 2
                    anchors.verticalCenter: parent.verticalCenter
                    QGCLabel {
                        id:             restartBridgeLbl
                        anchors.centerIn: parent
                        text:           "재시작"
                        font.pointSize: ScreenTools.smallFontPointSize * 0.85
                        color:          "#FFFFFF"
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape:  Qt.PointingHandCursor
                        onClicked:    if (typeof bridgeManager !== "undefined" && bridgeManager) bridgeManager.restartBridge()
                    }
                }
                Rectangle {
                    radius: 3
                    color:  "#2C323D"
                    border.color: "#7A828E"
                    border.width: 1
                    implicitWidth:  discBridgeLbl.implicitWidth + 10
                    implicitHeight: discBridgeLbl.implicitHeight + 2
                    anchors.verticalCenter: parent.verticalCenter
                    QGCLabel {
                        id:             discBridgeLbl
                        anchors.centerIn: parent
                        text:           "해제"
                        font.pointSize: ScreenTools.smallFontPointSize * 0.85
                        color:          "#F2F4F8"
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape:  Qt.PointingHandCursor
                        onClicked:    if (typeof bridgeManager !== "undefined" && bridgeManager) bridgeManager.disconnectDatalink()
                    }
                }
            }
        }
    }

    //-- GD-GCS: DJI-style Front LiDAR Obstacle Radar Arc HUD (TFmini Plus / DISTANCE_SENSOR rotationNone)
    Item {
        id:                         gdFrontLidarHud
        anchors.horizontalCenter:   parent.horizontalCenter
        anchors.top:                parent.top
        anchors.topMargin:          _videoFullScreen ? Math.round(Math.max(46, parent.height * 0.048)) : (_layoutMargin * 0.5)
        width:                      260
        height:                     88
        z:                          QGroundControl.zOrderWidgets
        enabled:                    false   // non-blocking: mouse/touch pass through to map

        property var  _ds:          _activeVehicle ? _activeVehicle.distanceSensors : null
        property real _dist:        (_ds && _ds.rotationNone) ? _ds.rotationNone.rawValue : NaN
        property bool _hasFront:    _activeVehicle && _ds && _ds.telemetryAvailable && !isNaN(_dist) && _dist > 0.05 && _dist <= 10.0
        property int  _level:       !_hasFront ? 0 : (_dist < 2.0 ? 3 : (_dist < 5.0 ? 2 : 1))
        // 1 = Safe (green), 2 = Caution (amber), 3 = Danger (red)
        property color _accent:     _level === 3 ? "#E74C3C" : (_level === 2 ? "#F39C12" : "#2ECC71")
        property string _levelText: _level === 3 ? qsTr("위험") : (_level === 2 ? qsTr("주의") : qsTr("안전"))

        visible: _hasFront

        on_DistChanged:     lidarArcCanvas.requestPaint()
        on_LevelChanged:    lidarArcCanvas.requestPaint()
        onVisibleChanged:   if (visible) lidarArcCanvas.requestPaint()

        // Gentle pulse only in danger zone (< 2.0 m)
        SequentialAnimation on opacity {
            running:    gdFrontLidarHud.visible && gdFrontLidarHud._level === 3
            loops:      Animation.Infinite
            NumberAnimation { to: 0.55; duration: 320; easing.type: Easing.InOutQuad }
            NumberAnimation { to: 1.0;  duration: 320; easing.type: Easing.InOutQuad }
            onRunningChanged: if (!running) gdFrontLidarHud.opacity = 1.0
        }

        Canvas {
            id:             lidarArcCanvas
            anchors.fill:   parent
            antialiasing:   true

            onPaint: {
                const ctx = getContext("2d")
                ctx.reset()
                if (!gdFrontLidarHud._hasFront) return

                const cx = width * 0.5
                const cy = 128
                const radii = [116, 102, 88]    // outer, mid, inner
                const halfSpan = [0.56, 0.49, 0.42] // radians (~32°, 28°, 24°)
                const activeCount = gdFrontLidarHud._level // 1, 2, or 3 active arcs
                const accent = gdFrontLidarHud._level === 3 ? "231,76,60"
                             : (gdFrontLidarHud._level === 2 ? "243,156,18" : "46,204,113")

                // Subtle soft glow backdrop for DJI-style depth
                for (let i = 0; i < 3; i++) {
                    const isLit = (i < activeCount)
                    const a0 = -Math.PI / 2 - halfSpan[i]
                    const a1 = -Math.PI / 2 + halfSpan[i]

                    // Track shadow
                    ctx.beginPath()
                    ctx.arc(cx, cy, radii[i], a0, a1, false)
                    ctx.lineWidth = isLit ? 9 : 5
                    ctx.lineCap = "round"
                    ctx.strokeStyle = isLit ? ("rgba(" + accent + ",0.22)") : "rgba(255,255,255,0.10)"
                    ctx.stroke()

                    // Crisp foreground arc
                    ctx.beginPath()
                    ctx.arc(cx, cy, radii[i], a0, a1, false)
                    ctx.lineWidth = isLit ? 5.2 : 2.6
                    ctx.lineCap = "round"
                    ctx.strokeStyle = isLit ? ("rgba(" + accent + ",0.96)") : "rgba(255,255,255,0.22)"
                    ctx.stroke()
                }
            }
        }

        // Sleek floating distance pill tucked beneath the radar arcs
        Rectangle {
            anchors.horizontalCenter:   parent.horizontalCenter
            anchors.bottom:             parent.bottom
            radius:                     12
            color:                      Qt.rgba(0.06, 0.08, 0.12, 0.84)
            border.color:               gdFrontLidarHud._accent
            border.width:               1.2
            implicitWidth:              lidarPillRow.implicitWidth + 20
            implicitHeight:             24

            Row {
                id:                 lidarPillRow
                anchors.centerIn:   parent
                spacing:            6

                Rectangle {
                    width: 7; height: 7; radius: 4
                    anchors.verticalCenter: parent.verticalCenter
                    color: gdFrontLidarHud._accent
                }

                QGCLabel {
                    text:           qsTr("전방 ") + (gdFrontLidarHud._hasFront ? gdFrontLidarHud._dist.toFixed(1) : "--") + " m"
                    font.bold:      true
                    font.pointSize: ScreenTools.smallFontPointSize * 0.98
                    color:          "#FFFFFF"
                    anchors.verticalCenter: parent.verticalCenter
                }

                QGCLabel {
                    text:           gdFrontLidarHud._levelText
                    font.bold:      true
                    font.pointSize: ScreenTools.smallFontPointSize * 0.85
                    color:          gdFrontLidarHud._accent
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }

    FlyViewMissionCompleteDialog {
        missionController:      _missionController
        geoFenceController:     _geoFenceController
        rallyPointController:   _rallyPointController
    }

    // Prevent the map's PinchHandler from stealing touch grabs from the joystick pads (issue #13450)
    Binding {
        target:   mapControl
        property: "pinchZoomDisabledByVirtualJoysticks"
        value:    virtualJoystickMultiTouch.visible && virtualJoystickMultiTouch.item && virtualJoystickMultiTouch.item.stickActive
    }

    //-- Virtual Joystick
    Loader {
        id:                         virtualJoystickMultiTouch
        z:                          QGroundControl.zOrderTopMost + 1
        anchors.right:              parent.right
        anchors.rightMargin:        anchors.leftMargin
        height:                     Math.min(parent.height * 0.25, ScreenTools.defaultFontPixelWidth * 16)
        visible:                    _virtualJoystickEnabled && !QGroundControl.videoManager.fullScreen && !(_activeVehicle ? _activeVehicle.usingHighLatencyLink : false)
        anchors.bottom:             parent.bottom
        anchors.bottomMargin:       bottomLoaderMargin
        anchors.left:               parent.left
        anchors.leftMargin:         ( y > toolStrip.y + toolStrip.height ? toolStrip.width / 2 : toolStrip.width * 1.05 + toolStrip.x)
        source:                     "qrc:/qml/QGroundControl/FlyView/VirtualJoystick.qml"
        active:                     _virtualJoystickEnabled && !(_activeVehicle ? _activeVehicle.usingHighLatencyLink : false)

        property real bottomEdgeLeftInset:     parent.height-y
        property bool autoCenterThrottle:      QGroundControl.settingsManager.appSettings.virtualJoystickAutoCenterThrottle.rawValue
        property bool leftHandedMode:          QGroundControl.settingsManager.appSettings.virtualJoystickLeftHandedMode.rawValue
        property bool _virtualJoystickEnabled: QGroundControl.settingsManager.appSettings.virtualJoystick.rawValue
        property real bottomEdgeRightInset:    parent.height-y
        property var  _pipViewMargin:          _pipView.visible ? parentToolInsets.bottomEdgeLeftInset + ScreenTools.defaultFontPixelHeight * 2 :
                                               bottomRightRowLayout.height + ScreenTools.defaultFontPixelHeight * 1.5

        property var  bottomLoaderMargin:      _pipViewMargin >= parent.height / 2 ? parent.height / 2 : _pipViewMargin

        // Width is difficult to access directly hence this hack which may not work in all circumstances
        property real leftEdgeBottomInset:  visible ? bottomEdgeLeftInset + width/18 - ScreenTools.defaultFontPixelHeight*2 : 0
        property real rightEdgeBottomInset: visible ? bottomEdgeRightInset + width/18 - ScreenTools.defaultFontPixelHeight*2 : 0
        property real rootWidth:            _root.width
        property var  itemX:                virtualJoystickMultiTouch.x   // real X on screen

        onRootWidthChanged: virtualJoystickMultiTouch.status == Loader.Ready && visible ? virtualJoystickMultiTouch.item.uiTotalWidth = rootWidth : undefined
        onItemXChanged:     virtualJoystickMultiTouch.status == Loader.Ready && visible ? virtualJoystickMultiTouch.item.uiRealX = itemX : undefined

        //Loader status logic
        onLoaded: {
            if (virtualJoystickMultiTouch.visible) {
                virtualJoystickMultiTouch.item.calibration = true
                virtualJoystickMultiTouch.item.uiTotalWidth = rootWidth
                virtualJoystickMultiTouch.item.uiRealX = itemX
            } else {
                virtualJoystickMultiTouch.item.calibration = false
            }
        }
    }

    FlyViewToolStrip {
        id:                     toolStrip
        anchors.left:           parent.left
        anchors.top:            parent.top
        anchors.topMargin:      _videoFullScreen ? Math.round(Math.max(115, parent.height * 0.118)) : 0
        z:                      QGroundControl.zOrderWidgets
        maxHeight:              parent.height - y - parentToolInsets.bottomEdgeLeftInset - _toolsMargin
        visible:                !QGroundControl.videoManager.fullScreen

        onDisplayPreFlightChecklist: {
            if (!preFlightChecklistLoader.active) {
                preFlightChecklistLoader.active = true
            }
            preFlightChecklistLoader.item.open()
        }

        property real topEdgeLeftInset:     visible ? y + height : 0
        property real leftEdgeTopInset:     visible ? x + width : 0
        property real leftEdgeCenterInset:  leftEdgeTopInset
    }

    VehicleWarnings {
        anchors.centerIn:   parent
        z:                  QGroundControl.zOrderTopMost
    }

    MapScale {
        id:                 mapScale
        anchors.left:       toolStrip.right
        anchors.leftMargin: _toolsMargin
        anchors.top:        parent.top
        mapControl:         _mapControl
        autoHide:           true
        visible:            !ScreenTools.isTinyScreen && QGroundControl.corePlugin.options.flyView.showMapScale && QGCViewer3DManager.displayMode !== QGCViewer3DManager.View3D && mapControl.pipState.state === mapControl.pipState.fullState

        property real topEdgeCenterInset: visible ? y + height : 0
    }

    Viewer3DScaleBar {
        objectName:         "viewer3DScaleBar"
        anchors.left:       toolStrip.right
        anchors.leftMargin: _toolsMargin
        anchors.top:        parent.top
        controller:         _root.viewer3DCameraController
        autoHide:           true
        visible:            !ScreenTools.isTinyScreen && QGroundControl.corePlugin.options.flyView.showMapScale && QGCViewer3DManager.displayMode === QGCViewer3DManager.View3D && !!_root.viewer3DCameraController
    }

    Loader {
        id: preFlightChecklistLoader
        sourceComponent: preFlightChecklistPopup
        active: false
    }

    Component {
        id: preFlightChecklistPopup
        FlyViewPreFlightChecklistPopup {
        }
    }
}
