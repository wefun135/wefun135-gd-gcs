import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

import QGroundControl
import QGroundControl.Controls
import QGroundControl.FactControls

RowLayout {
    id:     _root
    spacing: 0

    property bool showIndicator: true

    property real fontPointSize: ScreenTools.largeFontPointSize
    property var  activeVehicle: QGroundControl.multiVehicleManager.activeVehicle

    property var    _editFieldWidth:        ScreenTools.defaultFontPixelWidth * 13
    property Fact   _mpcLandSpeedFact:      controller.getParameterFact(-1, "MPC_LAND_SPEED", false)
    property Fact   _precisionLandingFact:  controller.getParameterFact(-1, "RTL_PLD_MD", false)

    FactPanelController { id: controller }

    RowLayout {
        id:         rowLayout
        spacing:    0
        height:     parent.height

        QGCColoredImage {
            id:         flightModeIcon
            width:      ScreenTools.defaultFontPixelWidth * 2
            height:     ScreenTools.defaultFontPixelHeight * 0.75
            fillMode:   Image.PreserveAspectFit
            mipmap:     true
            color:      qgcPal.text
            source:     "/qmlimages/FlightModesComponentIcon.png"
            Layout.alignment:   Qt.AlignVCenter
        }

        Item {
            Layout.preferredWidth:  ScreenTools.defaultFontPixelWidth / 2
            height:                 1
        }

        QGCLabel {
            text:               activeVehicle ? activeVehicle.flightMode : qsTr("N/A", "No data to display")
            font.pointSize:     fontPointSize
            Layout.alignment:   Qt.AlignCenter

            MouseArea {
                anchors.fill:   parent
                onClicked:      indicatorDrawer.open()
            }
        }
    }

    Drawer {
        id:             indicatorDrawer
        y:              ScreenTools.toolbarHeight
        width:          mainLayout.width + (ScreenTools.defaultFontPixelWidth * 2)
        height:         mainWindow.height - y
        visible:        false
        modal:          true
        focus:          true
        dragMargin:     0
        closePolicy:    Popup.CloseOnEscape | Popup.CloseOnPressOutside

        background: Rectangle {
            color:      QGroundControl.globalPalette.window
            opacity:    0.75
        }

        Row {
            id:                 mainLayout
            anchors.margins:    ScreenTools.defaultFontPixelWidth
            anchors.top:        parent.top
            anchors.left:       parent.left
            anchors.bottom:     parent.bottom
            spacing:            ScreenTools.defaultFontPixelWidth * 2

            // Mode list
            QGCFlickable {
                anchors.top:        parent.top
                anchors.bottom:     parent.bottom
                width:              modeColumn.width
                contentHeight:      modeColumn.height

                ColumnLayout {
                    id:         modeColumn
                    spacing:    ScreenTools.defaultFontPixelWidth / 2

                    Repeater {
                        model: activeVehicle ? activeVehicle.flightModes : []

                        QGCButton {
                            text:               modelData
                            Layout.fillWidth:   true
                            visible: {
                                const lower = String(modelData).trim().toLowerCase()
                                if (lower.indexOf("position slow") !== -1 || lower.indexOf("포지션 슬로우") !== -1
                                    || lower.indexOf("저속 위치") !== -1 || lower.indexOf("위치 저속") !== -1) {
                                    return false
                                }
                                const blocked = ["manual", "수동", "수동 모드", "stabilized", "stabilize", "스테빌", "자세 안정화", "안정화", "acro", "아크로", "offboard", "오프보드"]
                                return blocked.indexOf(lower) === -1
                            }

                            onClicked: {
                                activeVehicle.flightMode = text
                                indicatorDrawer.close()
                            }
                        }
                    }
                }
            }

            // Settings
            ColumnLayout {
                width:      ScreenTools.defaultFontPixelWidth * 50
                spacing:    ScreenTools.defaultFontPixelWidth / 2

                RowLayout {
                    Layout.fillWidth: true

                    QGCLabel { Layout.fillWidth: true; text: qsTr("RTL Altitude") }
                    FactTextField {
                        fact:                   controller.getParameterFact(-1, "RTL_RETURN_ALT")
                        Layout.minimumWidth:    _editFieldWidth
                    }
                }

                RowLayout {
                    Layout.fillWidth:   true
                    visible:            _mpcLandSpeedFact && controller.vehicle && !controller.vehicle.fixedWing

                    QGCLabel { Layout.fillWidth: true; text: qsTr("Land Descent Rate:") }
                    FactTextField {
                        fact:                   _mpcLandSpeedFact
                        Layout.minimumWidth:    _editFieldWidth
                    }
                }

                RowLayout {
                    Layout.fillWidth:   true
                    visible:            _precisionLandingFact

                    QGCLabel { Layout.fillWidth: true; text: qsTr("Precision Landing") }
                    FactComboBox {
                        fact:                   _precisionLandingFact
                        indexModel:             false
                        sizeToContents:         true
                    }
                }
            }
        }
    }
}
