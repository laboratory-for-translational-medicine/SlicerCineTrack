"""
Shows the current 3D cine image as a see-through volume in the 3D view.
"""

import slicer
import vtk

# Opacity per CT value: skin and lung edges are faint, bones are clearer
CT_OPACITY = [(-820, 0), (-650, 0.03), (-450, 0.03), (-330, 0), (170, 0), (330, 0.06), (1300, 0.25)]
CT_COLORS = [(-1000, 0.5, 0.65, 0.85), (-400, 0.65, 0.78, 0.95), (150, 0.95, 0.85, 0.7),
             (1300, 1.0, 0.98, 0.92)]
# Other images have no fixed units: share of the brightest value
OTHER_OPACITY = [(0, 0), (0.15, 0), (0.4, 0.03), (1, 0.12)]


class ImageRendering:

  def __init__(self):
    self.nodes = []

  def canShow(self, volumeNode):
    return bool(volumeNode and volumeNode.IsA("vtkMRMLScalarVolumeNode") and volumeNode.GetImageData()
                and volumeNode.GetImageData().GetDataDimension() == 3
                and volumeNode.GetImageData().GetNumberOfScalarComponents() == 1)

  def show(self, volumeNode):
    """:param volumeNode: the volume to show, or None to show nothing"""
    for node in self.nodes:
      if slicer.mrmlScene.IsNodePresent(node):
        slicer.mrmlScene.RemoveNode(node)
    self.nodes = []
    if volumeNode is None:
      return
    displayNode = slicer.modules.volumerendering.logic().CreateDefaultVolumeRenderingNodes(volumeNode)
    self.nodes = [node for node in (displayNode, displayNode.GetVolumePropertyNode(),
                                    displayNode.GetROINode()) if node]
    # The module makes these nodes again when a saved scene is loaded
    for node in self.nodes:
      node.SaveWithSceneOff()
    self._setLook(displayNode.GetVolumePropertyNode().GetVolumeProperty(), volumeNode.GetImageData())
    displayNode.SetVisibility(True)

  def _setLook(self, volumeProperty, imageData):
    low, high = imageData.GetScalarRange()
    opacity, colors = vtk.vtkPiecewiseFunction(), vtk.vtkColorTransferFunction()
    if low < -500:  # only CT values go this low
      for point in CT_OPACITY:
        opacity.AddPoint(*point)
      for point in CT_COLORS:
        colors.AddRGBPoint(*point)
    else:
      for share, value in OTHER_OPACITY:
        opacity.AddPoint(low + share * (high - low), value)
      colors.AddRGBPoint(low, 0.35, 0.35, 0.4)
      colors.AddRGBPoint(high, 1.0, 1.0, 1.0)
    gradient = vtk.vtkPiecewiseFunction()
    gradient.AddPoint(0, 1)
    volumeProperty.SetScalarOpacity(opacity)
    volumeProperty.SetColor(colors)
    volumeProperty.SetGradientOpacity(gradient)
    volumeProperty.ShadeOn()
    volumeProperty.SetAmbient(0.35)
    volumeProperty.SetDiffuse(0.7)
    volumeProperty.SetSpecular(0.15)
