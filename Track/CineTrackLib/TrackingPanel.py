"""
The "Track Target" section of the module: outline a target, run a tracker, choose which result to
play, and correct the images where the target is lost.
"""

import os

import ctk
import numpy as np
import qSlicerSegmentationsModuleWidgetsPythonQt
import qt
import slicer
import sitkUtils
import vtk

from CineTrackLib.problem import TrackingCancelled, TrackingError, TrackingProblem, \
  TrackingResult, findPlaneDirections
from CineTrackLib.results import RESULT_ATTRIBUTE, addResult, exportResult, readResult, writeResult
from CineTrackLib.trackers import availableTrackers

# Marks a copy of a result, so that a correction never changes what an algorithm has found
EDITED_ATTRIBUTE = "SlicerCineTrack.EditedCopy"
IMPORTED = "Imported"
REFERENCE_NAME = "Tracking Reference Volume"
EFFECTS = ["Paint", "Draw", "Erase", "Level tracing", "Threshold", "Fill between slices",
           "Islands", "Smoothing"]


class TrackingPanel:
  """
  :param module: the TrackWidget, which holds the images, the target and the player
  """

  def __init__(self, module):
    self.module = module
    self.editor = None
    self.editorNodes = []
    self.referenceVolumeNode = None
    self.inputs = None
    self.playedBrowserId = None  # of the player while it plays the selected result
    self.movedImage = None  # index of the image where the user moves the target
    self.movedTransformNode = None
    self.movedObserver = None
    self._buildWidget()

  # Layout

  def _buildWidget(self):
    self.widget = ctk.ctkCollapsibleButton()
    self.widget.text = "Track Target"
    form = qt.QFormLayout(self.widget)

    self.referenceSelector = ctk.ctkPathLineEdit()
    self.referenceSelector.filters = ctk.ctkPathLineEdit.Files | ctk.ctkPathLineEdit.Readable
    self.referenceSelector.settingKey = "TrackingReferenceVolume"
    self.referenceSelector.showHistoryButton = False
    self.referenceSelector.setToolTip(
      "3D image on which the target is outlined. Needed only if the cine images show planes in more "
      "than one direction.")
    form.addRow("Reference Volume: ", self.referenceSelector)

    self.startImageBox = qt.QSpinBox()
    self.startImageBox.minimum = 1
    self.startImageBox.setToolTip(
      "The image on which the target is outlined. Tracking starts here and runs in both directions.")
    form.addRow("Start Image: ", self.startImageBox)

    self.drawButton = qt.QPushButton("Draw Target")
    self.drawButton.setToolTip("Outline the target on the start image, or on the reference volume.")
    self.targetLabel = qt.QLabel()
    self.targetLabel.wordWrap = True
    targetLayout = qt.QHBoxLayout()
    targetLayout.addWidget(self.drawButton)
    targetLayout.addWidget(self.targetLabel, 1)
    form.addRow("Target: ", targetLayout)

    self.editorArea = qt.QWidget()
    self.editorLayout = qt.QVBoxLayout(self.editorArea)
    self.editorLayout.setContentsMargins(0, 0, 0, 0)
    self.useTargetButton = qt.QPushButton("Use This Target")
    self.cancelDrawingButton = qt.QPushButton("Cancel")
    editorButtons = qt.QHBoxLayout()
    editorButtons.addWidget(self.useTargetButton)
    editorButtons.addWidget(self.cancelDrawingButton)
    self.editorLayout.addLayout(editorButtons)
    self.editorArea.hide()
    form.addRow(self.editorArea)

    self.algorithmSelector = qt.QComboBox()
    for name, tracker in availableTrackers().items():
      self.algorithmSelector.addItem(name)
      self.algorithmSelector.setItemData(self.algorithmSelector.count - 1, tracker.description,
                                         qt.Qt.ToolTipRole)
    form.addRow("Algorithm: ", self.algorithmSelector)

    self.searchDistanceBox = self._millimetreBox(1, 100, 15)
    self.searchDistanceBox.setToolTip("How far the target can move between two images.")
    self.marginBox = self._millimetreBox(0, 50, 5)
    self.marginBox.setToolTip("How much of the surroundings of the target is compared too.")
    settingsLayout = qt.QHBoxLayout()
    settingsLayout.addWidget(self.searchDistanceBox)
    settingsLayout.addWidget(qt.QLabel("Margin:"))
    settingsLayout.addWidget(self.marginBox)
    settingsLayout.addStretch(1)
    form.addRow("Search Distance: ", settingsLayout)

    self.runButton = qt.QPushButton("Run Tracking")
    form.addRow("", self.runButton)

    self.resultSelector = slicer.qMRMLNodeComboBox()
    self.resultSelector.nodeTypes = ["vtkMRMLTableNode"]
    self.resultSelector.addAttribute("vtkMRMLTableNode", RESULT_ATTRIBUTE)
    self.resultSelector.addEnabled = False
    self.resultSelector.removeEnabled = True
    self.resultSelector.renameEnabled = True
    self.resultSelector.noneEnabled = True
    self.resultSelector.noneDisplay = "No result selected"
    self.resultSelector.setMRMLScene(slicer.mrmlScene)
    self.resultSelector.setToolTip("Select a result to play it.")
    self.importButton = qt.QPushButton("Import...")
    self.importButton.setToolTip("Load a transforms file as a result, for example to compare with it.")
    self.exportButton = qt.QPushButton("Export...")
    self.exportButton.setToolTip("Save this result as a transforms file (.csv).")
    resultLayout = qt.QHBoxLayout()
    resultLayout.addWidget(self.resultSelector, 1)
    resultLayout.addWidget(self.importButton)
    resultLayout.addWidget(self.exportButton)
    form.addRow("Result: ", resultLayout)

    self.moveButton = qt.QPushButton("Move Target")
    self.moveButton.setToolTip("Put the target in its right place in the image that is shown now.")
    moveLayout = qt.QHBoxLayout()
    moveLayout.addWidget(self.moveButton)
    moveLayout.addStretch(1)
    form.addRow("Correct Image: ", moveLayout)

    self.moveArea = qt.QWidget()
    moveAreaLayout = qt.QVBoxLayout(self.moveArea)
    moveAreaLayout.setContentsMargins(0, 0, 0, 0)
    self.moveLabel = qt.QLabel()
    self.moveLabel.wordWrap = True
    moveAreaLayout.addWidget(self.moveLabel)
    positionLayout = qt.QHBoxLayout()
    self.positionBoxes = []
    for label, tooltip in (("X:", "Towards the patient's left"), ("Y:", "Towards the patient's back"),
                           ("Z:", "Towards the patient's head")):
      box = self._millimetreBox(-500, 500, 0)
      box.decimals = 1
      box.setToolTip(tooltip)
      positionLayout.addWidget(qt.QLabel(label))
      positionLayout.addWidget(box, 1)
      self.positionBoxes.append(box)
    moveAreaLayout.addLayout(positionLayout)
    self.usePositionButton = qt.QPushButton("Use This Position")
    self.cancelMoveButton = qt.QPushButton("Cancel")
    moveButtons = qt.QHBoxLayout()
    moveButtons.addWidget(self.usePositionButton)
    moveButtons.addWidget(self.cancelMoveButton)
    moveAreaLayout.addLayout(moveButtons)
    self.moveArea.hide()
    form.addRow(self.moveArea)

    self.statusLabel = qt.QLabel()
    self.statusLabel.wordWrap = True
    form.addRow("", self.statusLabel)

    self.referenceSelector.connect("currentPathChanged(QString)", self.onReferenceChanged)
    self.drawButton.connect("clicked()", self.onDraw)
    self.useTargetButton.connect("clicked()", self.onUseTarget)
    self.cancelDrawingButton.connect("clicked()", self.stopDrawing)
    self.runButton.connect("clicked()", self.onRun)
    self.resultSelector.connect("currentNodeChanged(vtkMRMLNode*)", self.onResultSelected)
    self.importButton.connect("clicked()", self.onImport)
    self.exportButton.connect("clicked()", self.onExport)
    self.moveButton.connect("clicked()", self.onMoveTarget)
    self.usePositionButton.connect("clicked()", self.onUsePosition)
    self.cancelMoveButton.connect("clicked()", self.stopMoving)
    for box in self.positionBoxes:
      box.connect("valueChanged(double)", self.onPositionTyped)

  def _millimetreBox(self, minimum, maximum, value):
    box = qt.QDoubleSpinBox()
    box.minimum, box.maximum, box.value = minimum, maximum, value
    box.decimals = 0
    box.suffix = " mm"
    return box

  def refresh(self):
    """Update the section after a change of the images or the target."""
    parameters = self.module.customParamNode
    hasImages = bool(parameters.sequenceNode2DImages)
    targetNode = self.module.targetVolumeNode()
    inputs = (parameters.sequenceNode2DImages.GetID() if hasImages else None,
              targetNode.GetID() if targetNode else None)
    if inputs != self.inputs:
      # The result gives positions of the previous target
      self.inputs = inputs
      self.resultSelector.setCurrentNode(None)
    browser = parameters.sequenceBrowserNode
    if self.playedBrowserId and not self.playsResult():
      self.resultSelector.setCurrentNode(None)
    if self.movedImage is not None and (not browser or browser.GetSelectedItemNumber() != self.movedImage):
      self.stopMoving()
    drawing = self.editorArea.isVisibleTo(self.widget)
    moving = self.movedImage is not None
    self.startImageBox.maximum = max(1, parameters.totalImages)
    self.drawButton.enabled = hasImages and not drawing
    self.runButton.enabled = \
      hasImages and targetNode is not None and not drawing and not moving
    self.importButton.enabled = hasImages and not drawing and not moving
    self.exportButton.enabled = self.resultSelector.currentNode() is not None
    self.resultSelector.enabled = not drawing and not moving
    self.moveButton.enabled = self.playsResult() and not drawing and not moving
    if self.module.isPrewarpedMode():
      self.targetLabel.text = "Tracking needs one segmentation file, not one per image."
    elif targetNode is None:
      self.targetLabel.text = "Draw it here, or load a segmentation file above"
    elif parameters.path3DSegmentation:
      self.targetLabel.text = "From the segmentation file"
    else:
      self.targetLabel.text = "Drawn in Slicer"

  def reset(self):
    """Clear the inputs of the section. The results stay in the scene."""
    self.stopDrawing()
    self._removeReferenceVolume()
    self.referenceSelector.currentPath = ""
    self.stopMoving()
    self.resultSelector.setCurrentNode(None)
    self.statusLabel.text = ""

  # Images

  def _frames(self):
    sequence = self.module.customParamNode.sequenceNode2DImages
    return [sitkUtils.PullVolumeFromSlicer(sequence.GetNthDataNode(i))
            for i in range(sequence.GetNumberOfDataNodes())]

  def onReferenceChanged(self, path):
    self._removeReferenceVolume()
    if os.path.isfile(path):
      with slicer.util.tryWithErrorDisplay("The reference volume could not be loaded."):
        volumeNode = slicer.util.loadVolume(path, {"singleFile": True, "show": False})
        volumeNode.SetName(REFERENCE_NAME)
        self.referenceVolumeNode = volumeNode

  def restoreReferenceVolume(self):
    """Use the reference volume of a scene that was loaded."""
    self.referenceVolumeNode = slicer.mrmlScene.GetFirstNode(REFERENCE_NAME, "vtkMRMLScalarVolumeNode")
    if self.referenceVolumeNode and self.referenceVolumeNode.GetStorageNode():
      wasBlocked = self.referenceSelector.blockSignals(True)
      self.referenceSelector.currentPath = self.referenceVolumeNode.GetStorageNode().GetFileName() or ""
      self.referenceSelector.blockSignals(wasBlocked)

  def _removeReferenceVolume(self):
    if self.referenceVolumeNode:
      slicer.mrmlScene.RemoveNode(self.referenceVolumeNode)
    self.referenceVolumeNode = None

  # Target

  def onDraw(self):
    try:
      planeDirections = findPlaneDirections(self._frames())
    except TrackingError as error:
      slicer.util.warningDisplay(str(error), "Draw Target")
      return
    if self.referenceVolumeNode:
      imageNode = self.referenceVolumeNode
    elif len(set(planeDirections)) > 1:
      slicer.util.warningDisplay("These images show planes in more than one direction. Select the 3D "
                                 "reference volume first, and outline the target on it.", "Draw Target")
      return
    else:
      sequence = self.module.customParamNode.sequenceNode2DImages
      imageNode = slicer.mrmlScene.AddNode(slicer.vtkMRMLScalarVolumeNode())
      imageNode.CopyContent(sequence.GetNthDataNode(self.startImageBox.value - 1))
      imageNode.SetName("Tracking Start Image")
      imageNode.CreateDefaultDisplayNodes()
      self.editorNodes.append(imageNode)

    browser = self.module.customParamNode.sequenceBrowserNode
    if browser:
      browser.SetPlaybackActive(False)
    self.module.resetVisuals(reset=False)

    segmentationNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode", "Tracking Target")
    segmentationNode.CreateDefaultDisplayNodes()
    segmentationNode.SetReferenceImageGeometryParameterFromVolumeNode(imageNode)
    segmentId = segmentationNode.GetSegmentation().AddEmptySegment("Target", "Target")
    # Not the node of the Segment Editor module, so that its settings do not change
    editorNode = slicer.mrmlScene.AddNode(slicer.vtkMRMLSegmentEditorNode())
    self.editorNodes += [segmentationNode, editorNode]

    if not self.editor:
      self.editor = qSlicerSegmentationsModuleWidgetsPythonQt.qMRMLSegmentEditorWidget()
      self.editor.setEffectNameOrder(EFFECTS)
      self.editor.unorderedEffectsVisible = False
      self.editor.segmentationNodeSelectorVisible = False
      self.editor.sourceVolumeNodeSelectorVisible = False
      self.editor.switchToSegmentationsButtonVisible = False
      self.editor.setMRMLScene(slicer.mrmlScene)
      self.editorLayout.insertWidget(0, self.editor)
    self.editor.setMRMLSegmentEditorNode(editorNode)
    self.editor.setSegmentationNode(segmentationNode)
    self.editor.setSourceVolumeNode(imageNode)
    self.editor.setCurrentSegmentID(segmentId)
    self.editor.setActiveEffectByName("Paint")

    self._showForDrawing(imageNode)
    self.editorArea.show()
    self.refresh()

  def _showForDrawing(self, imageNode):
    slicer.util.setSliceViewerLayers(background=imageNode, foreground=None, label=None, fit=True)
    bounds = [0.0] * 6
    imageNode.GetRASBounds(bounds)
    center = [(bounds[2 * i] + bounds[2 * i + 1]) / 2 for i in range(3)]
    layoutManager = slicer.app.layoutManager()
    for name in layoutManager.sliceViewNames():
      layoutManager.sliceWidget(name).mrmlSliceNode().JumpSlice(*center)

  def onUseTarget(self):
    segmentationNode = self.editor.segmentationNode()
    imageNode = self.editor.sourceVolumeNode()
    segmentIds = segmentationNode.GetSegmentation().GetSegmentIDs()
    target = sum(slicer.util.arrayFromSegmentBinaryLabelmap(segmentationNode, segmentId, imageNode)
                 for segmentId in segmentIds) > 0
    if not target.any():
      slicer.util.warningDisplay("The target is empty. Outline the target first.", "Draw Target")
      return

    volumeNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode")
    volumeNode.CopyOrientation(imageNode)
    slicer.util.updateVolumeFromArray(volumeNode, target.astype(np.uint8))
    volumeNode.CreateDefaultDisplayNodes()
    self.stopDrawing()

    parameters = self.module.customParamNode
    self.module.removeTargetNodes()
    parameters.files3DSegmentations = []
    parameters.path3DSegmentation = ""
    self.module.useTargetVolume(volumeNode)
    self.module.showTrackingResult(np.zeros((parameters.totalImages, 3)))
    self.module.goToImage(self.startImageBox.value)

  def stopDrawing(self):
    """Close the editor and remove its nodes."""
    if not self.editorNodes:
      return
    self.editorArea.hide()
    if self.editor:
      self.editor.setActiveEffect(None)
      self.editor.setSegmentationNode(None)
      self.editor.setMRMLSegmentEditorNode(None)
    for node in self.editorNodes:
      slicer.mrmlScene.RemoveNode(node)
    self.editorNodes = []
    if self.module.customParamNode:
      self.refresh()

  # Tracking

  def onRun(self):
    try:
      result = self._track()
    except TrackingError as error:
      slicer.util.warningDisplay(str(error), "Run Tracking")
      return
    except TrackingCancelled:
      self.statusLabel.text = "Tracking was cancelled."
      return
    self.resultSelector.setCurrentNode(addResult(result))

  def _track(self):
    if self.module.isPrewarpedMode():
      raise TrackingError("Tracking needs one segmentation file, not one per image.")
    corrections = {}
    if self.playsResult():
      result = readResult(self.resultSelector.currentNode())
      corrections = {index: result.translations[index] for index in np.flatnonzero(result.corrected)}
    problem = TrackingProblem(
      self._frames(),
      sitkUtils.PullVolumeFromSlicer(self.module.targetVolumeNode()),
      startIndex=self.startImageBox.value - 1,
      referenceVolume=(sitkUtils.PullVolumeFromSlicer(self.referenceVolumeNode)
                       if self.referenceVolumeNode else None),
      corrections=corrections)
    tracker = availableTrackers()[self.algorithmSelector.currentText](
      searchDistance=self.searchDistanceBox.value, margin=self.marginBox.value)

    dialog = slicer.util.createProgressDialog(
      labelText="Tracking the target", maximum=len(problem.frames), windowTitle="Run Tracking")

    def progress(finished, count):
      dialog.value = finished
      slicer.app.processEvents()
      return not dialog.wasCanceled

    try:
      return tracker.track(problem, progress)
    finally:
      dialog.close()

  # Results

  def playsResult(self):
    browser = self.module.customParamNode.sequenceBrowserNode
    return bool(browser and browser.GetID() == self.playedBrowserId)

  def onResultSelected(self, node):
    self.playedBrowserId = None
    if self.module.customParamNode:
      self.statusLabel.text = self._playResult(node) if node else ""
      self.module.comparePanel.update()
      self.refresh()

  def _playResult(self, node):
    """
    Play the result, and stay at the image that is shown now.
    :return: text for the user
    """
    parameters = self.module.customParamNode
    if not parameters.sequenceNode2DImages or self.module.targetVolumeNode() is None:
      return "Select the cine images and the target to play this result."
    result = readResult(node)
    if len(result.scores) != parameters.totalImages:
      return "This result belongs to other images."
    browser = parameters.sequenceBrowserNode
    imageNumber = browser.GetSelectedItemNumber() + 1 if browser else 1
    self.module.showTrackingResult(result.translations)
    if imageNumber > 1:
      self.module.goToImage(imageNumber)
    self.playedBrowserId = parameters.sequenceBrowserNode.GetID()

    text = []
    if result.corrected.any():
      images = formatRanges(np.flatnonzero(result.corrected) + 1)
      text.append(f"Corrected by hand: {images}. Run Tracking keeps these positions and follows the "
                  "target from them.")
    if result.lowScore.any():
      images = formatRanges(np.flatnonzero(result.lowScore) + 1)
      text.append(f"Check these images, their match score is low: {images}.")
    elif np.isfinite(result.scores).any():
      text.append("No image has a low match score.")
    return " ".join(text)

  def onImport(self):
    path = qt.QFileDialog.getOpenFileName(slicer.util.mainWindow(), "Import Result", "",
                                          "Transforms file (*.csv *.txt *.xls *.xlsx)")
    if path:
      with slicer.util.tryWithErrorDisplay("The file could not be loaded."):
        self.importResult(path)

  def importResult(self, path, name=None):
    """
    Load a transforms file as a result, and select it if there is a target to play it with.
    :return: the new table, or None if the file does not fit the images
    """
    logic = self.module.logic
    headers = logic.getColumnNamesFromTransformsInput(path)
    if not headers:
      return None
    axes = [header for axis in "XYZ" for header in headers if str(header).strip().upper() == axis]
    count = self.module.customParamNode.totalImages
    translations = logic.validateTransformsInput(path, count, axes if len(axes) == 3 else headers[:3])
    if translations is None:
      return None
    nothing = np.zeros(count, dtype=bool)
    node = addResult(
      TrackingResult(IMPORTED, np.array(translations), np.full(count, np.nan), nothing, nothing),
      name or os.path.splitext(os.path.basename(path))[0])
    if self.module.targetVolumeNode():
      self.resultSelector.setCurrentNode(node)
    return node

  def onExport(self):
    node = self.resultSelector.currentNode()
    path = qt.QFileDialog.getSaveFileName(slicer.util.mainWindow(), "Export Result",
                                          f"{node.GetName()}.csv", "Transforms file (*.csv)")
    if path:
      with slicer.util.tryWithErrorDisplay("The result could not be saved."):
        exportResult(node, path)

  # Corrections

  def onMoveTarget(self):
    """Show handles on the target in the current image."""
    parameters = self.module.customParamNode
    browser = parameters.sequenceBrowserNode
    browser.SetPlaybackActive(False)
    self.movedImage = browser.GetSelectedItemNumber()
    transformNode = browser.GetProxyNode(parameters.sequenceNodeTransforms)
    center = self._targetCenter()
    transformNode.SetCenterOfTransformation(*center)
    if browser.GetProxyNode(parameters.sequenceNode2DImages).GetImageData().GetDataDimension() == 3:
      x, y, z = readResult(self.resultSelector.currentNode()).translations[self.movedImage]
      slicer.modules.markups.logic().JumpSlicesToLocation(center[0] - x, center[1] - y, center[2] + z, False)
    transformNode.CreateDefaultDisplayNodes()
    displayNode = transformNode.GetDisplayNode()
    displayNode.SetEditorTranslationEnabled(True)
    displayNode.SetEditorTranslationSliceEnabled(True)
    for setOff in (displayNode.SetEditorRotationEnabled, displayNode.SetEditorRotationSliceEnabled,
                   displayNode.SetEditorScalingEnabled, displayNode.SetEditorScalingSliceEnabled):
      setOff(False)
    for setOn in (displayNode.SetEditorVisibility, displayNode.SetEditorVisibility3D,
                  displayNode.SetEditorSliceIntersectionVisibility):
      setOn(True)
    self.movedTransformNode = transformNode
    self.movedObserver = transformNode.AddObserver(
      slicer.vtkMRMLTransformNode.TransformModifiedEvent, lambda caller, event: self._updatePositionBoxes())
    self._updatePositionBoxes()
    self.moveLabel.text = (f"Image {self.movedImage + 1}: drag the gray dot in the target, or type how "
                           "far the target is from its first outline.")
    self.moveArea.show()
    self.refresh()

  def _targetCenter(self):
    """Return the center of the target in RAS, before it is moved."""
    node = self.module.targetVolumeNode()
    k, j, i = np.argwhere(slicer.util.arrayFromVolume(node) > 0).mean(axis=0)
    matrix = vtk.vtkMatrix4x4()
    node.GetIJKToRASMatrix(matrix)
    return matrix.MultiplyPoint((i, j, k, 1))[:3]

  def _movedPosition(self):
    matrix = vtk.vtkMatrix4x4()
    self.movedTransformNode.GetMatrixTransformToParent(matrix)
    return np.array([-matrix.GetElement(0, 3), -matrix.GetElement(1, 3), matrix.GetElement(2, 3)])

  def _updatePositionBoxes(self):
    for box, value in zip(self.positionBoxes, self._movedPosition()):
      wasBlocked = box.blockSignals(True)
      box.value = value
      box.blockSignals(wasBlocked)

  def onPositionTyped(self, value):
    if self.movedTransformNode:
      x, y, z = [box.value for box in self.positionBoxes]
      matrix = vtk.vtkMatrix4x4()
      for row, distance in enumerate((-x, -y, z)):
        matrix.SetElement(row, 3, distance)
      self.movedTransformNode.SetMatrixTransformToParent(matrix)

  def onUsePosition(self):
    index, position = self.movedImage, self._movedPosition()
    self.stopMoving()
    node = self.resultSelector.currentNode()
    result = readResult(node)
    result.translations[index], result.scores[index] = position, 1.0
    result.lowScore[index], result.corrected[index] = False, True
    if node.GetAttribute(EDITED_ATTRIBUTE):
      writeResult(node, result)
      self.onResultSelected(node)
    else:
      node = addResult(result, f"{node.GetName()} corrected")
      node.SetAttribute(EDITED_ATTRIBUTE, "1")
      self.resultSelector.setCurrentNode(node)

  def stopMoving(self):
    """Remove the handles, and put the target back to its place in the result."""
    if self.movedImage is None:
      return
    self.movedImage = None
    self.moveArea.hide()
    node, self.movedTransformNode = self.movedTransformNode, None
    node.RemoveObserver(self.movedObserver)
    if slicer.mrmlScene.IsNodePresent(node):
      slicer.mrmlScene.RemoveNode(node.GetDisplayNode())
    parameters = self.module.customParamNode
    if parameters and parameters.sequenceBrowserNode:
      slicer.modules.sequences.logic().UpdateProxyNodesFromSequences(parameters.sequenceBrowserNode)
      self.refresh()


def formatRanges(numbers):
  """Format sorted numbers as short text: [4, 5, 6, 10] becomes "4-6, 10"."""
  ranges = []
  for number in map(int, numbers):
    if ranges and number == ranges[-1][1] + 1:
      ranges[-1][1] = number
    else:
      ranges.append([number, number])
  return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in ranges)
