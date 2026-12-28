#-----------------------------------------------------------------------------
set(MODULE_NAME Track)

#-----------------------------------------------------------------------------
set(MODULE_PYTHON_SCRIPTS
  ${MODULE_NAME}.py
  utils/Helper.py
  utils/TrackLogic.py
  CineTrackLib/__init__.py
  CineTrackLib/ComparePanel.py
  CineTrackLib/ImageRendering.py
  CineTrackLib/MotionChart.py
  CineTrackLib/problem.py
  CineTrackLib/results.py
  CineTrackLib/samples.py
  CineTrackLib/series.py
  CineTrackLib/trackers.py
  CineTrackLib/TrackingPanel.py
  )

set(MODULE_PYTHON_RESOURCES
  Resources/Icons/${MODULE_NAME}.png
  Resources/UI/${MODULE_NAME}.ui
  Resources/Icons/media-control-icons/next.png
  Resources/Icons/media-control-icons/pause.png
  Resources/Icons/media-control-icons/play.png
  Resources/Icons/media-control-icons/previous.png
  Resources/Icons/media-control-icons/stop.png
  Resources/Icons/ViewMore.png
  Resources/Icons/ViewMore2.png
  Resources/Icons/CineTrackLung.png
  Resources/Icons/CineTrackMRPlanes.png
  )

#-----------------------------------------------------------------------------
slicerMacroBuildScriptedModule(
  NAME ${MODULE_NAME}
  SCRIPTS ${MODULE_PYTHON_SCRIPTS}
  RESOURCES ${MODULE_PYTHON_RESOURCES}
  WITH_GENERIC_TESTS
  )

#-----------------------------------------------------------------------------
if(BUILD_TESTING)

  # Register the unittest subclass in the main script as a ctest.
  # Note that the test will also be available at runtime.
  slicer_add_python_unittest(SCRIPT ${MODULE_NAME}.py)

  # Additional build-time testing
  add_subdirectory(Testing)
endif()
