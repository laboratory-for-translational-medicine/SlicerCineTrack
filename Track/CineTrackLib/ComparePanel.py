"""
The "Compare Results" section of the module: motion chart, difference between two results, and the
outline of the second result on the images.
"""

import ctk
import numpy as np
import qt
import slicer
import vtk
from vtk.util.numpy_support import numpy_to_vtk

from CineTrackLib.MotionChart import MotionChart
from CineTrackLib.results import RESULT_ATTRIBUTE, readResult

OTHER_COLOR = "#e24d8b"
LARGE_DIFFERENCE = 3.0  # in mm
MAIN_DIRECTION, DIFFERENCE, SCORE = "Direction with the most motion", "Difference", "Match score"
AXES = ["Left-right (X)", "Front-back (Y)", "Head-foot (Z)"]
AXIS_TITLES = ["X, to the left (mm)", "Y, to the back (mm)", "Z, to the head (mm)"]


class ComparePanel:
  """
  :param module: the TrackWidget, which holds the images, the target and the player
  :param resultSelector: selects the result that is played
  """

  def __init__(self, module, resultSelector):
    self.module = module
    self.resultSelector = resultSelector
    self.outlineNodes = []
    self.result = self.other = None

    self.widget = ctk.ctkCollapsibleButton()
    self.widget.text = "Compare Results"
    self.widget.collapsed = True
    form = qt.QFormLayout(self.widget)

    self.otherSelector = slicer.qMRMLNodeComboBox()
    self.otherSelector.nodeTypes = ["vtkMRMLTableNode"]
    self.otherSelector.addAttribute("vtkMRMLTableNode", RESULT_ATTRIBUTE)
    self.otherSelector.addEnabled = False
    self.otherSelector.removeEnabled = False
    self.otherSelector.noneEnabled = True
    self.otherSelector.noneDisplay = "No other result"
    self.otherSelector.setMRMLScene(slicer.mrmlScene)
    self.otherSelector.setToolTip("The second result has a pink outline on the images.")
    form.addRow("Compare With: ", self.otherSelector)

    self.valueSelector = qt.QComboBox()
    self.valueSelector.addItems([MAIN_DIRECTION, *AXES, DIFFERENCE, SCORE])
    form.addRow("Show: ", self.valueSelector)

    self.chart = MotionChart(self.onImageClicked)
    form.addRow(self.chart.widget)
    self.summaryLabel = qt.QLabel()
    self.summaryLabel.wordWrap = True
    form.addRow(self.summaryLabel)

    self.otherSelector.connect("currentNodeChanged(vtkMRMLNode*)", lambda node: self.update())
    self.valueSelector.connect("currentIndexChanged(int)", lambda index: self.updateChart())

  def update(self):
    """Show the two selected results."""
    self._removeOutline()
    node, result = self.resultSelector.currentNode(), None
    if self.module.customParamNode and node:
      result = readResult(node)
    otherNode = self.otherSelector.currentNode()
    self.other = readResult(otherNode) if result and otherNode and otherNode is not node else None
    if self.other and len(self.other.scores) != len(result.scores):
      self.other = None
      self.summaryLabel.text = "The second result belongs to other images."
    elif self.other:
      self.summaryLabel.text = summarize(result, self.other)
      self._addOutline()
    else:
      self.summaryLabel.text = "" if result else "Select a result above to see its motion."
    self.result = result
    self.updateChart()
    self.showCurrentImage()

  def updateChart(self):
    self.chart.widget.visible = self.result is not None
    if not self.result:
      return
    results = [(self.resultSelector.currentNode().GetName(), self.result, self._targetColor())]
    if self.other:
      results.append((self.otherSelector.currentNode().GetName(), self.other, qt.QColor(OTHER_COLOR)))
    choice = self.valueSelector.currentText
    if choice == SCORE:
      title, values = "Match score", [result.scores for _, result, _ in results]
    elif choice == DIFFERENCE and self.other:
      title, values = "Difference (mm)", [_distances(self.result, self.other)]
    else:
      axis = AXES.index(choice) if choice in AXES else int(np.ptp(self.result.translations, axis=0).argmax())
      title, values = AXIS_TITLES[axis], [result.translations[:, axis] for _, result, _ in results]
    self.chart.show(
      [(name, line, color, np.flatnonzero(result.corrected))
       for (name, result, color), line in zip(results, values)], title)

  def showCurrentImage(self):
    """Follow the player."""
    browser = self.module.customParamNode.sequenceBrowserNode if self.module.customParamNode else None
    if not browser or not self.result:
      return
    index = max(0, browser.GetSelectedItemNumber())
    self.chart.showImage(index + 1)
    if self.outlineNodes and index < len(self.other.scores):
      x, y, z = self.other.translations[index]
      matrix = vtk.vtkMatrix4x4()
      for row, value in enumerate((-x, -y, z)):
        matrix.SetElement(row, 3, value)
      self.outlineNodes[0].SetMatrixTransformToParent(matrix)

  def onImageClicked(self, number):
    if self.module.customParamNode.sequenceBrowserNode:
      self.module.goToImage(number)

  def _targetColor(self):
    labelMap = slicer.mrmlScene.GetSubjectHierarchyNode().GetItemDataNode(
      self.module.customParamNode.node3DSegmentationLabelMap)
    color = [0.0, 0.7, 0.0, 1.0]
    if labelMap and labelMap.GetDisplayNode() and labelMap.GetDisplayNode().GetColorNode():
      labelMap.GetDisplayNode().GetColorNode().GetColor(1, color)
    return qt.QColor.fromRgbF(*color[:3])

  def _addOutline(self):
    targetNode = self.module.targetVolumeNode()
    if not targetNode or self.other is None:
      return
    transformNode = slicer.vtkMRMLLinearTransformNode()
    transformNode.SetName("Second Result Position")
    modelNode = slicer.vtkMRMLModelNode()
    modelNode.SetName("Second Result Outline")
    for node in (transformNode, modelNode):
      node.SetHideFromEditors(True)
      node.SetSaveWithScene(False)
      self.outlineNodes.append(slicer.mrmlScene.AddNode(node))
    modelNode.SetAndObservePolyData(targetSurface(targetNode))
    modelNode.CreateDefaultDisplayNodes()
    display = modelNode.GetDisplayNode()
    display.SetSaveWithScene(False)
    color = qt.QColor(OTHER_COLOR)
    display.SetColor(color.redF(), color.greenF(), color.blueF())
    display.SetOpacity(0.5)
    display.SetSliceIntersectionOpacity(1.0)
    display.SetVisibility2D(True)
    display.SetSliceIntersectionThickness(3)
    modelNode.SetAndObserveTransformNodeID(transformNode.GetID())

  def _removeOutline(self):
    for node in self.outlineNodes:
      if slicer.mrmlScene.IsNodePresent(node):
        if node.IsA("vtkMRMLModelNode"):
          slicer.mrmlScene.RemoveNode(node.GetDisplayNode())
        slicer.mrmlScene.RemoveNode(node)
    self.outlineNodes = []


def targetSurface(volumeNode):
  """Make a closed surface around the voxels of the target, in RAS."""
  # An empty border closes the surface of a target that touches the side of the image
  target = np.pad(slicer.util.arrayFromVolume(volumeNode) != 0, 1).astype(np.uint8)
  image = vtk.vtkImageData()
  image.SetDimensions(target.shape[::-1])
  image.SetOrigin(-1, -1, -1)
  image.GetPointData().SetScalars(numpy_to_vtk(target.ravel(), deep=True))
  surface = vtk.vtkFlyingEdges3D()
  surface.SetInputData(image)
  surface.SetValue(0, 0.5)
  surface.ComputeScalarsOff()
  matrix = vtk.vtkMatrix4x4()
  volumeNode.GetIJKToRASMatrix(matrix)
  toRas = vtk.vtkTransform()
  toRas.SetMatrix(matrix)
  transform = vtk.vtkTransformPolyDataFilter()
  transform.SetInputConnection(surface.GetOutputPort())
  transform.SetTransform(toRas)
  transform.Update()
  return transform.GetOutput()


def _distances(result, other):
  return np.linalg.norm(result.translations - other.translations, axis=1)


def summarize(result, other):
  distances = _distances(result, other)
  farthest = int(distances.argmax())
  share = 100 * (distances > LARGE_DIFFERENCE).mean()
  return (f"Difference: {distances.mean():.1f} mm on average, at most {distances[farthest]:.1f} mm "
          f"(image {farthest + 1}). It is more than {LARGE_DIFFERENCE:g} mm in {share:.0f}% of the images.")
