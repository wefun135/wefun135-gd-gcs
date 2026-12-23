import QtQuick
import QtQuick.Controls
import QtLocation
import QtPositioning
import QtQuick.Dialogs

import QGroundControl
import QGroundControl.Controls
import QGroundControl.FlightMap

Map {
    id: _map

    plugin:     Plugin { name: "QGroundControl" }
    opacity:    0.99 // https://bugreports.qt.io/browse/QTBUG-82185

    property string mapName:                        'defaultMap'
    property bool   isSatelliteMap:                 activeMapType.name.indexOf("Satellite") > -1 || activeMapType.name.indexOf("Hybrid") > -1
    property var    gcsPosition:                    QGroundControl.qgcPositionManger.gcsPosition
    property real   gcsHeading:                     QGroundControl.qgcPositionManger.gcsHeading
    property bool   allowGCSLocationCenter:         false   ///< true: map will center/zoom to gcs location one time
    property bool   allowVehicleLocationCenter:     false   ///< true: map will center/zoom to vehicle location one time
    property bool   firstGCSPositionReceived:       false   ///< true: first gcs position update was responded to
    property bool   firstVehiclePositionReceived:   false   ///< true: first vehicle position update was responded to
    property bool   planView:                       false   ///< true: map being using for Plan view, items should be draggable
    property bool   pinchZoomDisabledByVirtualJoysticks: false ///< true: disable pinch-to-zoom while virtual joystick thumbs are down

    property var    _activeVehicle:             QGroundControl.multiVehicleManager.activeVehicle
    property var    _activeVehicleCoordinate:   _activeVehicle ? _activeVehicle.coordinate : QtPositioning.coordinate()

    //-- GD-GCS: Enforce map scale limits (5 m ~ 100 km on 100 px scale bar)
    readonly property real _gdMaxScaleMeters:   100000.0
    readonly property real _gdMinScaleMeters:   5.0
    readonly property real _gdMinZoomLevel:     _zoomForScaleMeters(_gdMaxScaleMeters)
    readonly property real _gdMaxZoomLevel:     _zoomForScaleMeters(_gdMinScaleMeters)
    property bool          _gdClampingZoom:     false
    property string        _gdZoomNoticeText:   ""

    minimumZoomLevel: _gdMinZoomLevel
    maximumZoomLevel: _gdMaxZoomLevel

    function _zoomForScaleMeters(targetMeters) {
        const lat = (_map.center && _map.center.isValid) ? Math.max(-80.0, Math.min(80.0, _map.center.latitude)) : 37.5
        const cosLat = Math.max(0.1736, Math.cos(lat * Math.PI / 180.0))
        const metersPerPx = targetMeters / 100.0
        const z = Math.log((156543.03392 * cosLat) / metersPerPx) / Math.LN2
        return Math.max(2.0, Math.min(23.0, z))
    }

    function _showZoomLimitNotice(text) {
        _gdZoomNoticeText = text
        gdZoomToastAnim.stop()
        gdZoomToast.opacity = 1.0
        gdZoomToast.visible = true
        gdZoomToastTimer.restart()
    }

    function _clampZoomTarget(desiredZoom) {
        if (desiredZoom < _gdMinZoomLevel - 0.0001) {
            _showZoomLimitNotice(qsTr("더이상 축소할 수 없습니다!"))
            return _gdMinZoomLevel
        }
        if (desiredZoom > _gdMaxZoomLevel + 0.0001) {
            _showZoomLimitNotice(qsTr("더이상 확대할 수 없습니다!"))
            return _gdMaxZoomLevel
        }
        return desiredZoom
    }

    onZoomLevelChanged: {
        if (_gdClampingZoom) {
            return
        }
        if (zoomLevel < _gdMinZoomLevel - 0.0001) {
            _gdClampingZoom = true
            zoomLevel = _gdMinZoomLevel
            _gdClampingZoom = false
            _showZoomLimitNotice(qsTr("더이상 축소할 수 없습니다!"))
        } else if (zoomLevel > _gdMaxZoomLevel + 0.0001) {
            _gdClampingZoom = true
            zoomLevel = _gdMaxZoomLevel
            _gdClampingZoom = false
            _showZoomLimitNotice(qsTr("더이상 확대할 수 없습니다!"))
        }
    }

    function setVisibleRegion(region) {
        // This works around a bug on Qt where if you set a visibleRegion and then the user moves or zooms the map
        // and then you set the same visibleRegion the map will not move/scale appropriately since it thinks there
        // is nothing to do.
        _map.visibleRegion = QtPositioning.rectangle(QtPositioning.coordinate(0, 0), QtPositioning.coordinate(0, 0))
        _map.visibleRegion = region
        _map.zoomLevel = _clampZoomTarget(_map.zoomLevel)
    }

    function _possiblyCenterToVehiclePosition() {
        if (!firstVehiclePositionReceived && allowVehicleLocationCenter && _activeVehicleCoordinate.isValid) {
            firstVehiclePositionReceived = true
            center = _activeVehicleCoordinate
            zoomLevel = QGroundControl.flightMapInitialZoom
        }
    }

    function centerToSpecifiedLocation() {
        specifyMapPositionDialogFactory.open()
    }

    QGCPopupDialogFactory {
        id: specifyMapPositionDialogFactory

        dialogComponent: specifyMapPositionDialog
    }

    Component {
        id: specifyMapPositionDialog
        EditPositionDialog {
            title:                  qsTr("Specify Position")
            coordinate:             center
            onCoordinateChanged:    center = coordinate
        }
    }

    // Center map to gcs location
    onGcsPositionChanged: {
        if (gcsPosition.isValid && allowGCSLocationCenter && !firstGCSPositionReceived && !firstVehiclePositionReceived) {
            firstGCSPositionReceived = true
            //-- Only center on gsc if we have no vehicle (and we are supposed to do so)
            var _activeVehicleCoordinate = _activeVehicle ? _activeVehicle.coordinate : QtPositioning.coordinate()
            if(QGroundControl.settingsManager.flyViewSettings.keepMapCenteredOnVehicle.rawValue || !_activeVehicleCoordinate.isValid)
                center = gcsPosition
        }
    }

    function updateActiveMapType() {
        var settings =  QGroundControl.settingsManager.flightMapSettings
        var fullMapName = settings.mapProvider.value + " " + settings.mapType.value

        for (var i = 0; i < _map.supportedMapTypes.length; i++) {
            if (fullMapName === _map.supportedMapTypes[i].name) {
                _map.activeMapType = _map.supportedMapTypes[i]
                return
            }
        }
    }

    on_ActiveVehicleCoordinateChanged: _possiblyCenterToVehiclePosition()

    onMapReadyChanged: {
        if (_map.mapReady) {
            updateActiveMapType()
            _possiblyCenterToVehiclePosition()
        }
    }

    Connections {
        target: QGroundControl.settingsManager.flightMapSettings.mapType
        function onRawValueChanged() { updateActiveMapType() }
    }

    Connections {
        target: QGroundControl.settingsManager.flightMapSettings.mapProvider
        function onRawValueChanged() { updateActiveMapType() }
    }

    signal mapPanStart
    signal mapPanStop
    signal mapClicked(var position)
    signal mapRightClicked(var position)
    signal mapPressAndHold(var position)

    PinchHandler {
        id:      pinchHandler
        target:  null
        // Disabled while virtual joystick thumbs are down. The default grabPermissions include
        // CanTakeOverFromItems, which lets this handler steal touch grabs from the joystick pads'
        // MultiPointTouchAreas and zoom the map instead. The permission can't be removed since
        // pinch on the map itself must take over from the panning MultiPointTouchArea below.
        // See GitHub issue #13450.
        enabled: !_map.pinchZoomDisabledByVirtualJoysticks

        property var pinchStartGeoCoord     // geo coordinate under centroid at pinch start
        property var pinchStartScreenPoint  // screen point of centroid at pinch start

        onActiveChanged: {
            if (active) {
                // Capture both the screen point and its geo coordinate once at pinch start.
                // alignCoordinateToPoint requires a fixed screen anchor; using the live
                // centroid.position causes the map to pan as fingers drift.
                pinchStartScreenPoint = pinchHandler.centroid.position
                pinchStartGeoCoord    = _map.toCoordinate(pinchStartScreenPoint, false)
            }
        }
        onScaleChanged: (delta) => {
            const desired = _map.zoomLevel + Math.log2(delta)
            const next = _clampZoomTarget(desired)
            if (Math.abs(next - _map.zoomLevel) > 0.0001) {
                _gdClampingZoom = true
                _map.zoomLevel = next
                _gdClampingZoom = false
                _map.alignCoordinateToPoint(pinchStartGeoCoord, pinchStartScreenPoint)
            }
        }
    }

    WheelHandler {
        // WheelHandler's default acceptedDevices=Mouse silently drops trackpad scroll events on
        // multiple platforms:
        //   - Linux/Wayland (QTBUG-112394 / QTBUG-112432): the Wayland
        //     protocol exposes no way to distinguish a mouse from a trackpad, so Qt registers all
        //     pointer devices as TouchPad.
        //   - xcb / XWayland: Wayland pointer events are translated back to X11 and device-type
        //     metadata is lost — physical mouse scroll events arrive as PointerDevice.TouchPad.
        //   - macOS (cocoa): trackpad scroll events are correctly reported as PointerDevice.TouchPad
        //     but are excluded by the Mouse-only default.
        // Accepting both Mouse and TouchPad on all platforms is harmless and covers every case.
        acceptedDevices:    PointerDevice.Mouse | PointerDevice.TouchPad
        rotationScale:      1 / 120

        onWheel: (event) => {
            const zoomDelta = event.angleDelta.y * rotationScale
            if (Math.abs(zoomDelta) < 0.0001) {
                return
            }
            const mouseGeoPos = _map.toCoordinate(Qt.point(event.x, event.y), false)
            const desired = _map.zoomLevel + zoomDelta
            const next = _clampZoomTarget(desired)
            if (Math.abs(next - _map.zoomLevel) > 0.0001) {
                _gdClampingZoom = true
                _map.zoomLevel = next
                _gdClampingZoom = false
                _map.alignCoordinateToPoint(mouseGeoPos, Qt.point(event.x, event.y))
            }
        }
    }

    // We specifically do not use a DragHandler for panning. It just causes too many problems if you overlay anything else like a Flickable above it.
    // Causes all sorts of crazy problems where dragging/scrolling  no longerr works on items above in the hierarchy.
    // Since we are using a MouseArea we also can't use TapHandler for clicks. So we handle that here as well.
    MultiPointTouchArea {
        id: multiTouchArea
        anchors.fill: parent
        maximumTouchPoints: 1
        mouseEnabled: true

        property bool dragActive: false
        property real lastMouseX
        property real lastMouseY
        property bool isPressed: false
        property bool pressAndHold: false

        onPressed: (touchPoints) => {
            lastMouseX = touchPoints[0].x
            lastMouseY = touchPoints[0].y
            isPressed = true
            pressAndHold = false
            pressAndHoldTimer.start()
        }

        onGestureStarted: (gesture) => {
            dragActive = true
            gesture.grab()
            mapPanStart()
        }

        onUpdated: (touchPoints) => {
            if (dragActive) {
                let deltaX = touchPoints[0].x - lastMouseX
                let deltaY = touchPoints[0].y - lastMouseY
                if (Math.abs(deltaX) >= 1.0 || Math.abs(deltaY) >= 1.0) {
                    _map.pan(lastMouseX - touchPoints[0].x, lastMouseY - touchPoints[0].y)
                    lastMouseX = touchPoints[0].x
                    lastMouseY = touchPoints[0].y
                }
            }
        }

        onReleased: (touchPoints) => {
            isPressed = false
            pressAndHoldTimer.stop()
            if (dragActive) {
                _map.pan(lastMouseX - touchPoints[0].x, lastMouseY - touchPoints[0].y)
                dragActive = false
                mapPanStop()
            } else if (!pressAndHold) {
                mapClicked(Qt.point(touchPoints[0].x, touchPoints[0].y))
            }
            pressAndHold = false
        }

        Timer {
            id: pressAndHoldTimer
            interval: 600        // hold duration in ms
            repeat: false

            onTriggered: {
                if (multiTouchArea.isPressed && !multiTouchArea.dragActive) {
                    multiTouchArea.pressAndHold = true
                    mapPressAndHold(Qt.point(multiTouchArea.lastMouseX, multiTouchArea.lastMouseY))
                }
            }
        }
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.RightButton
        propagateComposedEvents: true

        onPressed: (mouseEvent) => {
            if (mouseEvent.button === Qt.RightButton) {
                mapRightClicked(Qt.point(mouseEvent.x, mouseEvent.y))
            }
        }
    }

    /// Ground Station location
    MapQuickItem {
        anchorPoint.x:  sourceItem.width / 2
        anchorPoint.y:  sourceItem.height / 2
        visible:        gcsPosition.isValid && !planView
        coordinate:     gcsPosition

        sourceItem: Image {
            id:             mapItemImage
            source:         isNaN(gcsHeading) ? "/res/QGCLogoFull.svg" : "/res/QGCLogoArrow.svg"
            mipmap:         true
            antialiasing:   true
            fillMode:       Image.PreserveAspectFit
            height:         ScreenTools.defaultFontPixelHeight * (isNaN(gcsHeading) ? 1.75 : 2.5 )
            sourceSize.height: height
            transform: Rotation {
                origin.x:       mapItemImage.width  / 2
                origin.y:       mapItemImage.height / 2
                angle:          isNaN(gcsHeading) ? 0 : gcsHeading
            }
        }
    }

    //-- GD-GCS: Non-blocking inline toast for map zoom limits (5m ~ 100km)
    Rectangle {
        id:                         gdZoomToast
        anchors.horizontalCenter:   parent.horizontalCenter
        anchors.top:                parent.top
        anchors.topMargin:          ScreenTools.defaultFontPixelHeight * 4
        z:                          9999
        visible:                    false
        opacity:                    0.0
        radius:                     8
        color:                      Qt.rgba(0.06, 0.12, 0.24, 0.90)
        border.color:               "#4D94FF"
        border.width:               1.2
        implicitWidth:              gdZoomToastLabel.implicitWidth + 28
        implicitHeight:             gdZoomToastLabel.implicitHeight + 14

        QGCLabel {
            id:                 gdZoomToastLabel
            anchors.centerIn:   parent
            text:               _map._gdZoomNoticeText
            font.bold:          true
            font.pointSize:     ScreenTools.defaultFontPointSize * 1.05
            color:              "#FFFFFF"
        }

        Timer {
            id:          gdZoomToastTimer
            interval:    1600
            repeat:      false
            onTriggered: gdZoomToastAnim.start()
        }

        NumberAnimation {
            id:          gdZoomToastAnim
            target:      gdZoomToast
            property:    "opacity"
            from:        1.0
            to:          0.0
            duration:    350
            onFinished:  gdZoomToast.visible = false
        }
    }
} // Map
