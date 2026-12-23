# ============================================================================
# GD-GCS — Custom Build Configuration Overrides (QGC v5.1 / Qt 6 + CMake)
# ============================================================================

set(QGC_APP_NAME "GD-GCS" CACHE STRING "App Name" FORCE)
set(QGC_ORG_NAME "GD" CACHE STRING "Org Name" FORCE)
set(QGC_ORG_DOMAIN "gdgcs.local" CACHE STRING "Org Domain" FORCE)
set(QGC_PACKAGE_NAME "kr.co.gis.gdgcs" CACHE STRING "Package identifier" FORCE)
set(QGC_ANDROID_PACKAGE_NAME "kr.co.gis.gdgcs" CACHE STRING "Android package identifier" FORCE)

# macOS Icon
if(EXISTS "${CMAKE_SOURCE_DIR}/${QGC_CUSTOM_DIR}/res/icons/gd_gcs.icns")
    set(QGC_MACOS_ICON_PATH "${CMAKE_SOURCE_DIR}/${QGC_CUSTOM_DIR}/res/icons/gd_gcs.icns" CACHE FILEPATH "MacOS Icon Path" FORCE)
endif()

# Windows Application Icon (추후 .ico 배치 시 자동 적용)
if(EXISTS "${CMAKE_SOURCE_DIR}/${QGC_CUSTOM_DIR}/deploy/windows/gd_gcs.ico")
    set(QGC_WINDOWS_ICON_PATH "${CMAKE_SOURCE_DIR}/${QGC_CUSTOM_DIR}/deploy/windows/gd_gcs.ico" CACHE FILEPATH "Windows Icon Path" FORCE)
endif()
