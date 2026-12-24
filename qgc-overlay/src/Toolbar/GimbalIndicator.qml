import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import QGroundControl
import QGroundControl.Controls
import QGroundControl.FactControls

Item {
    id:             control
    objectName:     "toolbar_gimbalIndicator"
    anchors.top:    parent ? parent.top : undefined
    anchors.bottom: parent ? parent.bottom : undefined
    width:          gimbalChip.implicitWidth

    property var    activeVehicle:              QGroundControl.multiVehicleManager.activeVehicle
    property var    gimbalController:           activeVehicle ? activeVehicle.gimbalController : null
    property var    gimbals:                    gimbalController ? gimbalController.gimbals : null
    property var    activeGimbal:               gimbalController ? gimbalController.activeGimbal : null
    property bool   showIndicator:              gimbals ? gimbals.count > 0 : false
    property bool   multiGimbalSetup:           gimbals ? gimbals.count > 1 : false
    property bool   joystickButtonsAvailable:   activeVehicle ? joystickManager.activeJoystickEnabledForActiveVehicle : false
    property bool   showAzimuth:                QGroundControl.settingsManager.gimbalControllerSettings.toolbarIndicatorShowAzimuth.rawValue
    property var    _gimbalControllerSettings:  QGroundControl.settingsManager.gimbalControllerSettings

    // Step angle used by the D-pad (1 / 5 / 15 deg)
    property real   _stepDeg:                   5.0
    property int    _activeTab:                 0   // 0 = 제어, 1 = 설정
    property real   _pitchVal:                  (activeGimbal && !isNaN(activeGimbal.absolutePitch.rawValue)) ? activeGimbal.absolutePitch.rawValue : 0.0
    property real   _yawVal:                    (activeGimbal && !isNaN(showAzimuth ? activeGimbal.absoluteYaw.rawValue : activeGimbal.bodyYaw.rawValue))
                                                    ? (showAzimuth ? activeGimbal.absoluteYaw.rawValue : activeGimbal.bodyYaw.rawValue)
                                                    : 0.0
    property real   _bodyYawVal:                (activeGimbal && !isNaN(activeGimbal.bodyYaw.rawValue)) ? activeGimbal.bodyYaw.rawValue : 0.0

    function gimbalName(gimbal) {
        return gimbal ? (gimbal.managerCompid.valueString + "-" + gimbal.deviceId.valueString) : ""
    }

    function nudgeGimbal(dPitch, dYaw) {
        if (!gimbalController || !activeGimbal) return
        const targetPitch = Math.max(-90, Math.min(25, _pitchVal + dPitch))
        const targetYaw   = Math.max(-170, Math.min(170, _bodyYawVal + dYaw))
        gimbalController.sendPitchBodyYaw(targetPitch, targetYaw, false)
    }

    QGCPalette { id: qgcPal }

    //-- Compact GD-GCS Toolbar Pill right beside Flight Mode
    Rectangle {
        id:                     gimbalChip
        anchors.verticalCenter: parent.verticalCenter
        height:                 Math.max(28, parent.height)
        implicitWidth:          chipRow.implicitWidth + 18
        radius:                 6
        color:                  gimbalChipMouse.containsMouse ? "#263348" : "#1B2230"
        border.color:           (activeGimbal && activeGimbal.gimbalHaveControl) ? "#2ECC71" : "#4D94FF"
        border.width:           1.2

        Row {
            id:                 chipRow
            anchors.centerIn:   parent
            spacing:            7

            QGCColoredImage {
                id:                     gimbalIndicatorIcon
                anchors.verticalCenter: parent.verticalCenter
                width:                  Math.min(24, gimbalChip.height - 8)
                height:                 width
                source:                 "/res/CameraGimbal.png"
                fillMode:               Image.PreserveAspectFit
                sourceSize.height:      height
                color:                  (activeGimbal && activeGimbal.gimbalHaveControl) ? "#2ECC71" : "#FFFFFF"
            }

            Column {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 0

                Row {
                    spacing: 5
                    QGCLabel {
                        text:           "A10T"
                        font.bold:      true
                        font.pointSize: ScreenTools.smallFontPointSize * 0.92
                        color:          "#4D94FF"
                    }
                    QGCLabel {
                        text:           activeGimbal && activeGimbal.retracted
                                            ? qsTr("수납")
                                            : (activeGimbal && activeGimbal.yawLock ? qsTr("고정") : qsTr("추종"))
                        font.pointSize: ScreenTools.smallFontPointSize * 0.85
                        color:          (activeGimbal && activeGimbal.yawLock) ? "#F39C12" : "#2ECC71"
                    }
                }

                Row {
                    spacing: 6
                    QGCLabel {
                        text:           "P " + _pitchVal.toFixed(0) + "°"
                        font.pointSize: ScreenTools.smallFontPointSize * 0.88
                        color:          "#E6ECF5"
                    }
                    QGCLabel {
                        text:           (showAzimuth ? "Az " : "Y ") + _yawVal.toFixed(0) + "°"
                        font.pointSize: ScreenTools.smallFontPointSize * 0.88
                        color:          "#E6ECF5"
                    }
                }
            }
        }

        MouseArea {
            id:           gimbalChipMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape:  Qt.PointingHandCursor
            onClicked:    mainWindow.showIndicatorDrawer(gimbalPopup, control)
        }
    }

    //-- Single clean tabbed drawer (showExpand: false prevents QGC dual-pane overlap)
    Component {
        id: gimbalPopup

        ToolIndicatorPage {
            showExpand:         false
            waitForParameters:  false
            contentComponent:   gimbalContentComponent
        }
    }

    Component {
        id: gimbalContentComponent

        Item {
            id:             popupRoot
            width:          320
            implicitWidth:  320
            implicitHeight: mainCol.implicitHeight

            Column {
                id:         mainCol
                width:      parent.width
                spacing:    10

                // 0. Clean Header + Tab Switcher (제어 / 설정)
                Rectangle {
                    width:          parent.width
                    height:         headerCol.implicitHeight + 16
                    radius:         8
                    color:          "#1C2331"
                    border.color:   "#003A8C"
                    border.width:   1
                    clip:           true

                    Column {
                        id:                 headerCol
                        anchors.left:       parent.left
                        anchors.right:      parent.right
                        anchors.top:        parent.top
                        anchors.margins:    8
                        spacing:            8

                        RowLayout {
                            width:   parent.width
                            spacing: 8

                            QGCColoredImage {
                                width:      22
                                height:     22
                                source:     "/res/CameraGimbal.png"
                                fillMode:   Image.PreserveAspectFit
                                color:      "#4D94FF"
                            }

                            Column {
                                spacing: 1
                                QGCLabel {
                                    text:           qsTr("짐벌 제어") + (activeGimbal ? ("  ·  " + control.gimbalName(activeGimbal)) : "")
                                    font.bold:      true
                                    font.pointSize: ScreenTools.defaultFontPointSize
                                    color:          "#FFFFFF"
                                }
                                Row {
                                    spacing: 5
                                    Rectangle {
                                        width: 7; height: 7; radius: 4
                                        anchors.verticalCenter: parent.verticalCenter
                                        color: (activeGimbal && activeGimbal.gimbalHaveControl) ? "#2ECC71" : "#7A828E"
                                    }
                                    QGCLabel {
                                        text:           (activeGimbal && activeGimbal.gimbalHaveControl) ? qsTr("제어권 보유") : qsTr("대기중")
                                        font.pointSize: ScreenTools.smallFontPointSize * 0.88
                                        color:          "#B6C2D4"
                                    }
                                }
                            }

                            Item { Layout.fillWidth: true }

                            // Control Acquire / Release button
                            Rectangle {
                                radius:         5
                                color:          (activeGimbal && activeGimbal.gimbalHaveControl) ? "#2C323D" : "#003A8C"
                                border.color:   (activeGimbal && activeGimbal.gimbalHaveControl) ? "#7A828E" : "#4D94FF"
                                border.width:   1
                                implicitWidth:  ctrlBtnLbl.implicitWidth + 14
                                implicitHeight: 26
                                visible:        activeGimbal && _gimbalControllerSettings.toolbarIndicatorShowAcquireReleaseControl.rawValue

                                QGCLabel {
                                    id:                 ctrlBtnLbl
                                    anchors.centerIn:   parent
                                    text:               (activeGimbal && activeGimbal.gimbalHaveControl) ? qsTr("해제") : qsTr("제어 획득")
                                    font.bold:          true
                                    font.pointSize:     ScreenTools.smallFontPointSize * 0.88
                                    color:              "#FFFFFF"
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape:  Qt.PointingHandCursor
                                    onClicked: {
                                        if (!activeGimbal || !gimbalController) return
                                        if (activeGimbal.gimbalHaveControl) gimbalController.releaseGimbalControl()
                                        else gimbalController.acquireGimbalControl()
                                    }
                                }
                            }
                        }

                        // Segmented Tabs: 조종 | 설정
                        Row {
                            width:   parent.width
                            spacing: 6

                            Repeater {
                                model: [ qsTr("조종"), qsTr("설정") ]
                                delegate: Rectangle {
                                    readonly property bool active: control._activeTab === index
                                    width:  (headerCol.width - 6) / 2
                                    height: 28
                                    radius: 5
                                    color:  active ? "#1E64C8" : "#141923"
                                    border.color: active ? "#4D94FF" : "#2E3746"
                                    border.width: 1

                                    QGCLabel {
                                        anchors.centerIn:   parent
                                        text:               modelData
                                        font.bold:          active
                                        font.pointSize:     ScreenTools.smallFontPointSize * 0.95
                                        color:              active ? "#FFFFFF" : "#9AA8BE"
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape:  Qt.PointingHandCursor
                                        onClicked:    control._activeTab = index
                                    }
                                }
                            }
                        }
                    }
                }

                // ========================================================
                // TAB 0: 조종 (Control Panel)
                // ========================================================
                Column {
                    width:   parent.width
                    spacing: 10
                    visible: control._activeTab === 0

                    // Multi-gimbal selector (only when >1 gimbal)
                    QGCComboBox {
                        id:         gimbalSelectorCombo
                        width:      parent.width
                        visible:    multiGimbalSetup
                        onCurrentIndexChanged: {
                            if (gimbals && currentIndex >= 0 && currentIndex < gimbals.count) {
                                gimbalController.activeGimbal = gimbals.get(currentIndex)
                            }
                        }
                        function _updateComboModel() {
                            if (!gimbals) return
                            let m = []
                            let ai = -1
                            for (var i = 0; i < gimbals.count; i++) {
                                var g = gimbals.get(i)
                                m.push(qsTr("짐벌 %1").arg(control.gimbalName(g)))
                                if (g === activeGimbal) ai = i
                            }
                            gimbalSelectorCombo.model = m
                            gimbalSelectorCombo.currentIndex = ai
                        }
                        Component.onCompleted: _updateComboModel()
                    }

                    // Live Pitch / Yaw Gauges
                    Row {
                        width:   parent.width
                        spacing: 8

                        // Pitch Card
                        Rectangle {
                            width:        (parent.width - 8) / 2
                            height:       60
                            radius:       8
                            color:        "#181B20"
                            border.color: "#2E3746"
                            border.width: 1
                            clip:         true

                            Column {
                                anchors.fill:    parent
                                anchors.margins: 9
                                spacing:         7

                                Item {
                                    width:  parent.width
                                    height: 18
                                    QGCLabel {
                                        anchors.left:           parent.left
                                        anchors.verticalCenter: parent.verticalCenter
                                        text:                   qsTr("상하 Pitch")
                                        font.pointSize:         ScreenTools.smallFontPointSize * 0.85
                                        color:                  "#9AA8BE"
                                    }
                                    QGCLabel {
                                        anchors.right:          parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        text:                   _pitchVal.toFixed(1) + "°"
                                        font.bold:              true
                                        font.pointSize:         ScreenTools.defaultFontPointSize * 1.05
                                        color:                  "#FFFFFF"
                                    }
                                }

                                Rectangle {
                                    width: parent.width; height: 6; radius: 3; color: "#2A313D"
                                    Rectangle {
                                        width:  parent.width * Math.max(0, Math.min(1, (_pitchVal + 90) / 115))
                                        height: parent.height; radius: 3; color: "#4D94FF"
                                    }
                                }
                            }
                        }

                        // Yaw Card
                        Rectangle {
                            width:        (parent.width - 8) / 2
                            height:       60
                            radius:       8
                            color:        "#181B20"
                            border.color: "#2E3746"
                            border.width: 1
                            clip:         true

                            Column {
                                anchors.fill:    parent
                                anchors.margins: 9
                                spacing:         7

                                Item {
                                    width:  parent.width
                                    height: 18
                                    QGCLabel {
                                        anchors.left:           parent.left
                                        anchors.verticalCenter: parent.verticalCenter
                                        text:                   showAzimuth ? qsTr("방위 Az") : qsTr("좌우 Yaw")
                                        font.pointSize:         ScreenTools.smallFontPointSize * 0.85
                                        color:                  "#9AA8BE"
                                    }
                                    QGCLabel {
                                        anchors.right:          parent.right
                                        anchors.verticalCenter: parent.verticalCenter
                                        text:                   _yawVal.toFixed(1) + "°"
                                        font.bold:              true
                                        font.pointSize:         ScreenTools.defaultFontPointSize * 1.05
                                        color:                  "#FFFFFF"
                                    }
                                }

                                Rectangle {
                                    width: parent.width; height: 6; radius: 3; color: "#2A313D"
                                    Rectangle {
                                        x:      Math.max(0, Math.min(parent.width - 12, parent.width * ((_yawVal + 170) / 340) - 6))
                                        width:  12; height: parent.height; radius: 3; color: "#2ECC71"
                                    }
                                }
                            }
                        }
                    }

                    // Tactile 3x3 D-Pad + Step Size
                    Rectangle {
                        width:        parent.width
                        height:       dpadCol.implicitHeight + 20
                        radius:       8
                        color:        "#181B20"
                        border.color: "#2E3746"
                        border.width: 1

                        Column {
                            id:                 dpadCol
                            anchors.centerIn:   parent
                            spacing:            10

                            Grid {
                                anchors.horizontalCenter: parent.horizontalCenter
                                columns: 3
                                rowSpacing: 6
                                columnSpacing: 6

                                Item { width: 64; height: 42 }

                                Rectangle {
                                    width: 64; height: 42; radius: 8
                                    color: upMouse.pressed ? "#1E64C8" : (upMouse.containsMouse ? "#2F3A4D" : "#242B38")
                                    border.color: "#4D94FF"; border.width: 1
                                    QGCLabel { anchors.centerIn: parent; text: "▲"; font.pointSize: ScreenTools.largeFontPointSize * 0.95; color: "#FFFFFF" }
                                    Timer { id: upRep; interval: 180; repeat: true; onTriggered: control.nudgeGimbal(control._stepDeg, 0) }
                                    MouseArea {
                                        id: upMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onPressed:  { control.nudgeGimbal(control._stepDeg, 0); upRep.start() }
                                        onReleased: upRep.stop()
                                        onCanceled: upRep.stop()
                                    }
                                }

                                Item { width: 64; height: 42 }

                                Rectangle {
                                    width: 64; height: 42; radius: 8
                                    color: leftMouse.pressed ? "#1E64C8" : (leftMouse.containsMouse ? "#2F3A4D" : "#242B38")
                                    border.color: "#4D94FF"; border.width: 1
                                    QGCLabel { anchors.centerIn: parent; text: "◀"; font.pointSize: ScreenTools.largeFontPointSize * 0.95; color: "#FFFFFF" }
                                    Timer { id: leftRep; interval: 180; repeat: true; onTriggered: control.nudgeGimbal(0, -control._stepDeg) }
                                    MouseArea {
                                        id: leftMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onPressed:  { control.nudgeGimbal(0, -control._stepDeg); leftRep.start() }
                                        onReleased: leftRep.stop()
                                        onCanceled: leftRep.stop()
                                    }
                                }

                                Rectangle {
                                    width: 64; height: 42; radius: 8
                                    color: ctrMouse.pressed ? "#002B68" : (ctrMouse.containsMouse ? "#1E64C8" : "#003A8C")
                                    border.color: "#4D94FF"; border.width: 1.4
                                    QGCLabel { anchors.centerIn: parent; text: qsTr("정면"); font.bold: true; font.pointSize: ScreenTools.smallFontPointSize * 0.98; color: "#FFFFFF" }
                                    MouseArea {
                                        id: ctrMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onClicked: if (gimbalController) gimbalController.centerGimbal()
                                    }
                                }

                                Rectangle {
                                    width: 64; height: 42; radius: 8
                                    color: rightMouse.pressed ? "#1E64C8" : (rightMouse.containsMouse ? "#2F3A4D" : "#242B38")
                                    border.color: "#4D94FF"; border.width: 1
                                    QGCLabel { anchors.centerIn: parent; text: "▶"; font.pointSize: ScreenTools.largeFontPointSize * 0.95; color: "#FFFFFF" }
                                    Timer { id: rightRep; interval: 180; repeat: true; onTriggered: control.nudgeGimbal(0, control._stepDeg) }
                                    MouseArea {
                                        id: rightMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onPressed:  { control.nudgeGimbal(0, control._stepDeg); rightRep.start() }
                                        onReleased: rightRep.stop()
                                        onCanceled: rightRep.stop()
                                    }
                                }

                                Item { width: 64; height: 42 }

                                Rectangle {
                                    width: 64; height: 42; radius: 8
                                    color: downMouse.pressed ? "#1E64C8" : (downMouse.containsMouse ? "#2F3A4D" : "#242B38")
                                    border.color: "#4D94FF"; border.width: 1
                                    QGCLabel { anchors.centerIn: parent; text: "▼"; font.pointSize: ScreenTools.largeFontPointSize * 0.95; color: "#FFFFFF" }
                                    Timer { id: downRep; interval: 180; repeat: true; onTriggered: control.nudgeGimbal(-control._stepDeg, 0) }
                                    MouseArea {
                                        id: downMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                        onPressed:  { control.nudgeGimbal(-control._stepDeg, 0); downRep.start() }
                                        onReleased: downRep.stop()
                                        onCanceled: downRep.stop()
                                    }
                                }

                                Item { width: 64; height: 42 }
                            }

                            // Step size chips
                            Row {
                                anchors.horizontalCenter: parent.horizontalCenter
                                spacing: 6

                                QGCLabel {
                                    anchors.verticalCenter: parent.verticalCenter
                                    text:           qsTr("이동 폭")
                                    font.pointSize: ScreenTools.smallFontPointSize * 0.88
                                    color:          "#9AA8BE"
                                }

                                Repeater {
                                    model: [
                                        { deg: 1,  label: "1° 미세" },
                                        { deg: 5,  label: "5° 보통" },
                                        { deg: 15, label: "15° 빠름" }
                                    ]
                                    delegate: Rectangle {
                                        readonly property bool selected: Math.abs(control._stepDeg - modelData.deg) < 0.1
                                        radius:         5
                                        color:          selected ? "#1E64C8" : "#242B38"
                                        border.color:   selected ? "#4D94FF" : "#3A4456"
                                        border.width:   1
                                        width:          stepLbl.implicitWidth + 16
                                        height:         24

                                        QGCLabel {
                                            id:                 stepLbl
                                            anchors.centerIn:   parent
                                            text:               modelData.label
                                            font.bold:          selected
                                            font.pointSize:     ScreenTools.smallFontPointSize * 0.86
                                            color:              "#FFFFFF"
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            cursorShape:  Qt.PointingHandCursor
                                            onClicked:    control._stepDeg = modelData.deg
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 2x2 One-click Preset Angles
                    Grid {
                        width:          parent.width
                        columns:        2
                        rowSpacing:     6
                        columnSpacing:  6

                        Repeater {
                            model: [
                                { id: "front", label: "정면  0°",     p: 0 },
                                { id: "diag",  label: "45° 하향",     p: -45 },
                                { id: "nadir", label: "직하 -90°",    p: -90 },
                                { id: "home",  label: "홈 위치 지시", p: 0 }
                            ]
                            delegate: Rectangle {
                                width:        (mainCol.width - 6) / 2
                                height:       34
                                radius:       6
                                color:        presetMouse.pressed ? "#1E64C8" : (presetMouse.containsMouse ? "#2C384B" : "#222937")
                                border.color: modelData.id === "nadir" ? "#4D94FF" : "#3A4456"
                                border.width: 1

                                QGCLabel {
                                    anchors.centerIn:   parent
                                    text:               modelData.label
                                    font.bold:          true
                                    font.pointSize:     ScreenTools.smallFontPointSize * 0.94
                                    color:              "#FFFFFF"
                                }
                                MouseArea {
                                    id: presetMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    onClicked: {
                                        if (!gimbalController) return
                                        if (modelData.id === "home") {
                                            if (activeVehicle) activeVehicle.guidedModeROI(activeVehicle.homePosition)
                                        } else if (modelData.id === "front") {
                                            gimbalController.centerGimbal()
                                        } else {
                                            gimbalController.sendPitchBodyYaw(modelData.p, control._bodyYawVal)
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // Yaw Mode Segmented Toggle + Retract
                    Row {
                        width:   parent.width
                        spacing: 6
                        visible: activeGimbal && (activeGimbal.supportsYawLock || activeGimbal.supportsRetract)

                        Rectangle {
                            width:        activeGimbal && activeGimbal.supportsRetract ? (parent.width - 70) / 2 : (parent.width - 6) / 2
                            height:       34
                            radius:       6
                            visible:      activeGimbal && activeGimbal.supportsYawLock
                            color:        (activeGimbal && !activeGimbal.yawLock) ? "#1E8449" : "#222937"
                            border.color: (activeGimbal && !activeGimbal.yawLock) ? "#2ECC71" : "#3A4456"
                            border.width: 1

                            QGCLabel {
                                anchors.centerIn:   parent
                                text:               qsTr("기체 추종")
                                font.bold:          activeGimbal && !activeGimbal.yawLock
                                font.pointSize:     ScreenTools.smallFontPointSize * 0.94
                                color:              "#FFFFFF"
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked:    if (gimbalController) gimbalController.setGimbalYawLock(false)
                            }
                        }

                        Rectangle {
                            width:        activeGimbal && activeGimbal.supportsRetract ? (parent.width - 70) / 2 : (parent.width - 6) / 2
                            height:       34
                            radius:       6
                            visible:      activeGimbal && activeGimbal.supportsYawLock
                            color:        (activeGimbal && activeGimbal.yawLock) ? "#B9770E" : "#222937"
                            border.color: (activeGimbal && activeGimbal.yawLock) ? "#F39C12" : "#3A4456"
                            border.width: 1

                            QGCLabel {
                                anchors.centerIn:   parent
                                text:               qsTr("방향 고정")
                                font.bold:          activeGimbal && activeGimbal.yawLock
                                font.pointSize:     ScreenTools.smallFontPointSize * 0.94
                                color:              "#FFFFFF"
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked:    if (gimbalController) gimbalController.setGimbalYawLock(true)
                            }
                        }

                        Rectangle {
                            width:        58
                            height:       34
                            radius:       6
                            visible:      activeGimbal && activeGimbal.supportsRetract
                            color:        "#4A2828"
                            border.color: "#E74C3C"
                            border.width: 1

                            QGCLabel {
                                anchors.centerIn:   parent
                                text:               qsTr("수납")
                                font.bold:          true
                                font.pointSize:     ScreenTools.smallFontPointSize * 0.92
                                color:              "#FFFFFF"
                            }
                            MouseArea {
                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                onClicked:    if (gimbalController) gimbalController.setGimbalRetract(true)
                            }
                        }
                    }
                }

                // ========================================================
                // TAB 1: 설정 (Settings Panel)
                // ========================================================
                Column {
                    width:   parent.width
                    spacing: 8
                    visible: control._activeTab === 1

                    SettingsGroupLayout {
                        width:          parent.width
                        heading:        qsTr("화면 드래그 제어")
                        showDividers:   false

                        FactCheckBoxSlider {
                            id:                 enableOnScreenControlCheckbox
                            Layout.fillWidth:   true
                            text:               qsTr("사용")
                            fact:               _gimbalControllerSettings.enableOnScreenControl
                        }

                        FactCheckBoxSlider {
                            Layout.fillWidth:   true
                            text:               qsTr("클릭 및 드래그")
                            fact:               _gimbalControllerSettings.clickAndDrag
                            visible:            enableOnScreenControlCheckbox.checked
                        }

                        LabelledFactTextField {
                            Layout.fillWidth: true
                            label:      qsTr("수평 FOV")
                            fact:       _gimbalControllerSettings.cameraHFov
                            visible:    enableOnScreenControlCheckbox.checked && !_gimbalControllerSettings.clickAndDrag.rawValue
                        }

                        LabelledFactTextField {
                            Layout.fillWidth: true
                            label:      qsTr("수직 FOV")
                            fact:       _gimbalControllerSettings.cameraVFov
                            visible:    enableOnScreenControlCheckbox.checked && !_gimbalControllerSettings.clickAndDrag.rawValue
                        }

                        LabelledFactTextField {
                            Layout.fillWidth: true
                            label:      qsTr("최대 속도")
                            fact:       _gimbalControllerSettings.cameraSlideSpeed
                            visible:    enableOnScreenControlCheckbox.checked && _gimbalControllerSettings.clickAndDrag.rawValue
                        }
                    }

                    SettingsGroupLayout {
                        width:          parent.width
                        heading:        qsTr("줌 속도")
                        showDividers:   false

                        LabelledFactTextField {
                            Layout.fillWidth: true
                            label:      qsTr("최대 속도")
                            fact:       _gimbalControllerSettings.zoomMaxSpeed
                        }

                        LabelledFactTextField {
                            Layout.fillWidth: true
                            label:      qsTr("최소 속도")
                            fact:       _gimbalControllerSettings.zoomMinSpeed
                        }
                    }

                    SettingsGroupLayout {
                        width: parent.width

                        FactCheckBoxSlider {
                            Layout.fillWidth:   true
                            text:               qsTr("지도에 방위각 표시")
                            fact:               _gimbalControllerSettings.showAzimuthIndicatorOnMap
                        }

                        FactCheckBoxSlider {
                            Layout.fillWidth:   true
                            text:               qsTr("툴바에 방위각(Az) 표시")
                            fact:               _gimbalControllerSettings.toolbarIndicatorShowAzimuth
                        }

                        FactCheckBoxSlider {
                            Layout.fillWidth:   true
                            text:               qsTr("제어권 획득/해제 버튼 표시")
                            fact:               _gimbalControllerSettings.toolbarIndicatorShowAcquireReleaseControl
                        }
                    }
                }
            }
        }
    }

    Connections {
        id:                         acquirePopupConnection
        property bool isPopupOpen:  false
        target:                     gimbalController
        function onShowAcquireGimbalControlPopup() {
            if (!acquirePopupConnection.isPopupOpen) {
                acquirePopupConnection.isPopupOpen = true
                QGroundControl.showMessageDialog(
                    control,
                    qsTr("짐벌 제어권 요청"),
                    qsTr("다른 사용자가 짐벌 제어권을 보유 중입니다. 제어권을 가져올까요?"),
                    Dialog.Yes | Dialog.No,
                    function() { if (gimbalController) gimbalController.acquireGimbalControl(); acquirePopupConnection.isPopupOpen = false },
                    function() { acquirePopupConnection.isPopupOpen = false }
                )
            }
        }
    }
}
