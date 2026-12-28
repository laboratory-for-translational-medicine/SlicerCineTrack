import slicer
from slicer.ScriptedLoadableModule import *
from slicer.util import arrayFromVolume
import qt, vtk, ctk
import numpy as np

import os, csv, re
import SimpleITK as sitk
import sitkUtils

from CineTrackLib.series import readSeries, seriesLayout

class TrackLogic(ScriptedLoadableModuleLogic):
  """This class should implement all the actual
  computation done by your module.  The interface
  should be such that other python code can import
  this class and make use of the functionality without
  requiring an instance of the Widget.
  Uses ScriptedLoadableModuleLogic base class, available at:
  https://github.com/Slicer/Slicer/blob/master/Base/Python/slicer/ScriptedLoadableModule.py
  """

  def __init__(self):
    """
    Called when the logic class is instantiated. Can be used for initializing member variables.
    """
    slicer.app.pythonConsole().clear()
    ScriptedLoadableModuleLogic.__init__(self)
    self.timer = qt.QTimer()
    self.redBackground = None 
    self.greenBackground = None
    self.yellowBackground = None
    self.backgrounds = {
      "Red": self.redBackground,
      "Green": self.greenBackground,
      "Yellow": self.yellowBackground
    }
    self.showSlicesIn3D = True  # for 3D images
    self.orientationToView = {}  # maps orientation string → view name, built once at Apply time
  
  def buildOrientationMap(self, sequenceBrowserNode, sequenceNode2DImages, layoutManager):
    """
    Scans every image in the sequence once and builds a permanent map of
    orientation → view name. This runs once at Apply time, never per frame.
    Example result: {"Sagittal": "Yellow", "Coronal": "Green"}
    """
    self.orientationToView = {}
    totalItems = sequenceNode2DImages.GetNumberOfDataNodes()

    for i in range(totalItems):
      sequenceBrowserNode.SetSelectedItemNumber(i)
      imageNode = sequenceBrowserNode.GetProxyNode(sequenceNode2DImages)
      if imageNode is None:
        continue

      # Compute orientation the same way getSliceWidget does
      tmpMatrix = vtk.vtkMatrix4x4()
      imageNode.GetIJKToRASMatrix(tmpMatrix)
      scanOrder = imageNode.ComputeScanOrderFromIJKToRAS(tmpMatrix)

      if scanOrder in ("LR", "RL"):
        orientation = "Sagittal"
      elif scanOrder in ("AP", "PA"):
        orientation = "Coronal"
      elif scanOrder in ("IS", "SI"):
        orientation = "Axial"
      else:
        print(f"buildOrientationMap: unrecognized scanOrder {scanOrder} at frame {i}, skipping.")
        continue

      # Only record the first image of each orientation — the view assignment never changes
      if orientation not in self.orientationToView:
        for viewName in layoutManager.sliceViewNames():
          widget = layoutManager.sliceWidget(viewName)
          if widget.sliceOrientation == orientation:
            self.orientationToView[orientation] = viewName
            break

    # Reset back to frame 0 after scanning
    sequenceBrowserNode.SetSelectedItemNumber(0)

    
  def setDefaultParameters(self, customParameterNode):
    """
    Initialize parameter node with default settings.
    """
    customParameterNode.totalImages = 0
    customParameterNode.fps = 5.0  # frames (i.e. images) per second
    customParameterNode.opacity = 1.0  # 100 %
    customParameterNode.overlayAsOutline = True
    customParameterNode.overlayColor = [0, 0.7, 0]

  def loadImagesIntoSequenceNode(self, shNode, paths):
    """
    Loads the cine images located in the provided paths into 3D Slicer. They are
    placed within a sequence node and the loaded image nodes are deleted thereafter.
    :param shNode: node representing the subject hierarchy
    :param paths: list of paths to the 2D images to be imported
    """
    # NOTE: This represents a node within the MRML scene, not within the subject hierarchy
    imagesSequenceNode = None

    # Find all the image file names within the provided paths
    imageFiles = []
    # Only accept valid file formats
    fileFormats = ['.*\\.mha', '.*\\.dcm', '.*\\.nrrd', '.*\\.nii', '.*\\.hdr', '.*\\.nhdr', '.*\\.mhd']
    for path in paths:
      validFormat = any(re.match(format, path) for format in fileFormats)
      if validFormat:
        imageFiles.append(path)
    imageFiles.sort()

    # One file can hold the whole series
    images = self.readSeriesFile(imageFiles[0]) if len(imageFiles) == 1 else None
    numImages = len(images) if images else len(imageFiles)

    # We only want to create a sequence node if image files were found within the provided paths
    if numImages != 0:
      imagesSequenceNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSequenceNode",
                                                              "Image Nodes Sequence")

      # Create a progress/loading bar to display the progress of the images loading process
      progressDialog = qt.QProgressDialog("Loading cine images", "Cancel",
                                          0, numImages)
      progressDialog.minimumDuration = 0

      for fileIndex in range(numImages):
        # If the 'Cancel' button was pressed, we want to return to a default state
        if progressDialog.wasCanceled:
          # Remove sequence node
          slicer.mrmlScene.RemoveNode(imagesSequenceNode)
          return None, True

        filepath = imageFiles[0] if images else imageFiles[fileIndex]
        nodeName = (f"Image {fileIndex + 1} ({os.path.basename(filepath)})")

        if images:
          isColor = images[fileIndex].GetNumberOfComponentsPerPixel() > 1
          loadedImageNode = sitkUtils.PushVolumeToSlicer(
            images[fileIndex], className="vtkMRMLVectorVolumeNode" if isColor else "vtkMRMLScalarVolumeNode")
          loadedImageNode.CreateDefaultDisplayNodes()
        else:
          loadedImageNode = slicer.util.loadVolume(filepath, {"singleFile": True, "show": False})
        loadedImageNode.SetName(nodeName)
        # Place image node into sequence
        imagesSequenceNode.SetDataNodeAtValue(loadedImageNode, str(fileIndex))
        # Remove loaded image node
        imageID = shNode.GetItemByDataNode(loadedImageNode)
        shNode.RemoveItem(imageID)

        #  Update how far we are in the progress bar
        progressDialog.setValue(fileIndex + 1)

        # This render step is needed for the progress bar to visually update in the GUI
        slicer.util.forceRenderAllViews()
        slicer.app.processEvents()

      print(f"{numImages} cine images were loaded into 3D Slicer")

      # We do the following to clear the view of the slices. I expected {"show": False} to
      # prevent anything from being shown at all, but the first loaded image will appear in the
      # foreground. This seems to be a bug in 3D Slicer.
      self.clearSliceForegrounds()

    return imagesSequenceNode, False

  def readSeriesFile(self, path):
    """
    Reads a file that holds more than one cine image.
    :return: list of SimpleITK images, or None if the file holds one image
    """
    layout = seriesLayout(path)
    if layout == "slices" and not slicer.util.confirmYesNoDisplay(
        f"{os.path.basename(path)} is one 3D image.\n\nDo its slices show the same place in the "
        "body at different times?", "Cine Images"):
      return None
    return None if layout == "image" else readSeries(path)

  def loadMasksIntoSequenceNode(self, shNode, paths):
    """
    Loads pre-warped segmentation masks (one per cine frame) into a sequence node
    as individual label map frames.
    """
    masksSequenceNode = None
    fileFormats = ['.*\\.mha', '.*\\.dcm', '.*\\.nrrd', '.*\\.nii', '.*\\.hdr', '.*\\.nhdr', '.*\\.mhd']
    maskFiles = sorted(p for p in paths
                       if any(re.match(f, p) for f in fileFormats))

    if len(maskFiles) != 0:
        masksSequenceNode = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLSequenceNode", "Per-Frame Mask Sequence")

        progressDialog = qt.QProgressDialog("Applyin segmentations per cine image", "Cancel",
                                            0, len(maskFiles))
        progressDialog.minimumDuration = 0

        for fileIndex in range(len(maskFiles)):
            if progressDialog.wasCanceled:
                slicer.mrmlScene.RemoveNode(masksSequenceNode)
                return None, True

            filepath = maskFiles[fileIndex]
            # "singleFile": True is essential — without it the archetype reader
            # stacks the per-frame masks into a single 3D volume.
            loadedMaskNode = slicer.util.loadVolume(
                filepath, {"singleFile": True, "show": False, "labelmap": True})
            loadedMaskNode.SetName(f"Mask {fileIndex + 1} ({os.path.basename(filepath)})")

            masksSequenceNode.SetDataNodeAtValue(loadedMaskNode, str(fileIndex))
            shNode.RemoveItem(shNode.GetItemByDataNode(loadedMaskNode))

            progressDialog.setValue(fileIndex + 1)
            slicer.util.forceRenderAllViews()
            slicer.app.processEvents()

        print(f"{len(maskFiles)} pre-warped masks were loaded into 3D Slicer")
        self.clearSliceForegrounds()

    return masksSequenceNode, False
  
  def getColumnNamesFromTransformsInput(self, filepath):
      
    fileName = os.path.basename(filepath)

    if re.match('.*\\.(csv|xls|xlsx|txt)', filepath):
      # Check that the transforms file is a .csv type
      if filepath.endswith('.csv'):
        encodings = ["utf-8-sig", "cp1252", "iso-8859-1", "latin1"]
        for encoding in encodings:
          try:
            with open(filepath, "r", encoding = encoding) as f:
              reader = csv.reader(f)
              headers = next(reader)
              # if we can read without error, break of the encoding loop
              break
          except:
            print(f"Encoding {encoding} failed, trying next encoding")
        return headers
   
      if filepath.endswith('.txt'):
        with open(filepath, "r") as f:
          headers = next(f).strip().split(',')
          return headers
      if filepath.endswith('.xlsx'):
        try:
          import openpyxl
        except ModuleNotFoundError:
          if slicer.util.confirmOkCancelDisplay(f"To load {fileName}, install the 'openpyxl' Python package. Click OK to install now."):
            try:
              # Create a loading popup
              messageBox = qt.QMessageBox()
              messageBox.setIcon(qt.QMessageBox.Information)
              messageBox.setWindowTitle("Package Installation")
              messageBox.setText("Installing 'openpyxl' package...")
              messageBox.setStandardButtons(qt.QMessageBox.NoButton)
              messageBox.show()
              slicer.app.processEvents()

              slicer.util.pip_install('openpyxl')
              openpyxl = __import__('openpyxl')

              messageBox.setText(f"'openpyxl' package installed successfully. {fileName} will now load.")
              slicer.app.processEvents()  # Process events to allow the dialog to update
              qt.QTimer.singleShot(3000, messageBox.accept)

              # Wait for user interaction
              while messageBox.isVisible():
                slicer.app.processEvents()
            except:
              slicer.util.warningDisplay(f"{fileName} file failed to load.\nPlease load a .csv or .txt file instead. ",
                                          "Failed to Load File")
              return
          else:
            slicer.util.warningDisplay(f"{fileName} failed to load.\nPlease load a .csv or .txt file instead. ",
                                      "Failed to Load File")
            return
        openpyxl = __import__('openpyxl')
        wb = openpyxl.load_workbook(filepath)
        sheet = wb.active
        headers = next(sheet.iter_rows(values_only=True))
        return headers
      elif filepath.endswith('.xls'):
        try:
          import xlrd
        except ModuleNotFoundError:
          if slicer.util.confirmOkCancelDisplay(f"To load {fileName}, install the 'xlrd' Python package. Click OK to install now."):
            try:
              # Create a loading popup
              messageBox = qt.QMessageBox()
              messageBox.setIcon(qt.QMessageBox.Information)
              messageBox.setWindowTitle("Package Installation")
              messageBox.setText("Installing 'xlrd' package...")
              messageBox.setStandardButtons(qt.QMessageBox.NoButton)
              messageBox.show()
              slicer.app.processEvents()

              slicer.util.pip_install('xlrd')
              xlrd = __import__('xlrd')


              messageBox.setText(f"'xlrd' package installed successfully. {fileName} will now load.")
              slicer.app.processEvents()  # Process events to allow the dialog to update
              qt.QTimer.singleShot(3000, messageBox.accept)

              # Wait for user interaction
              while messageBox.isVisible():
                slicer.app.processEvents()

              messageBox.hide()  # Hide the message box
            except:
              slicer.util.warningDisplay(f"{fileName} file not loaded.\nPlease load a .csv or .txt file instead. ",
                              "Failed to Load File")
              return
          else:
            slicer.util.warningDisplay(f"{fileName} file not loaded.\nPlease load a .csv or .txt file instead. ",
                                      "Failed to Load File")
            return 
        xlrd = __import__('xlrd')
        wb = xlrd.open_workbook(filepath)
        sheet = wb.sheet_by_index(0)
        return sheet.row_values(0)
    
    # if we get here, we failed to read the the headers -> print out warning and return a empty list for headers   
    slicer.util.warningDisplay(f"Cannot read header row from {fileName}.\nPlease load another file instead. ",
                                  "Failed to Load File")
    return []

  def validateTransformsInput(self, filepath, numImages,headers):
    """
    Checks to ensure that the data in the provided transformation file is valid and matches the
    number of 2D images that have been loaded into 3D Slicer.
    :param filepath: path to the transforms file (which should be a .csv file)
    :param numImages: the number of cine images that have already been loaded
    """
    # NOTE: The current logic of this function will only ensure that the first {numImages}
    # transformations found within the CSV file are valid, so playback can occur. The playback will
    # still occur if later transformations after the first {numImages} transformations are corrupt.
    transformationsList = []
    fileName = os.path.basename(filepath)
    fileExtension = os.path.splitext(filepath)[1]
    headerX = headers[0]
    headerY = headers[1]
    headerZ = headers[2]
    if re.match('.*\\.(csv|xls|xlsx|txt)', filepath):
      # Check that the transforms file is a .csv type
      if filepath.endswith('.csv'):
        encodings = ["utf-8-sig", "cp1252", "iso-8859-1", "latin1"]
        for encoding in encodings:
          try:
            with open(filepath, "r", encoding = encoding) as f:
              # Using a DictReader allows us to recognize the CSV header
              reader = csv.DictReader(f)
              for row in reader:
                # Extract floating point values from row
                transformationsList.append([float(row[headerX]), float(row[headerY]), float(row[headerZ])])
              
              # if we can read the file without error, break the encoding loop
              break
          except:
            print(f"Encoding {encoding} failed, trying next encoding")
          
      if len(transformationsList) == 0 and filepath.endswith('.csv'):
        slicer.util.warningDisplay(f"{fileName} file failed to load.\nPlease load another file instead. ",
                                  "Failed to Load File")
        return
      
      # Check that the transforms file is a .txt type
      elif filepath.endswith('.txt'):
        with open(filepath, "r") as f:
          next(f)
          for line in f:
            values = line.strip().split(',')
            try:
              x, y, z = map(float, values)
              transformationsList.append([x, y, z])
            except:
              # If there was an error reading the values, break out because we can't/shouldn't
              # perform the playback if the transformation data is corrupt or missing.
              slicer.util.warningDisplay(f"An error was encountered while reading the {fileExtension} file: "
                                   f"{fileName}",
                                   "Validation Error")
              break

      # Check that the transforms file is a .xlsx type
      elif filepath.endswith('.xlsx') :
        openpyxl = __import__('openpyxl')        
        wb = openpyxl.load_workbook(filepath)
        sheet = wb.active
        rows = iter(sheet.iter_rows(values_only=True))
        header_row = next(rows)
        
        x_index = header_row.index(headerX)
        y_index = header_row.index(headerY)
        z_index = header_row.index(headerZ)

        for row in rows:
          try:
            x, y, z = map(float, [row[x_index], row[y_index], row[z_index]])
            transformationsList.append([x,y,z])
          except Exception as e:
            slicer.util.warningDisplay(f"{fileName} file failed to load.\nPlease load a .csv or .txt file instead. ",
                                      "Failed to Load File")
            break
        
      # Check that the transforms file is a .xls type
      elif filepath.endswith('.xls'):
        xlrd = __import__('xlrd')    
        workbook = xlrd.open_workbook(filepath)
        sheet = workbook.sheet_by_index(0)
        header_row = sheet.row_values(0)
        
        x_index = header_row.index(headerX)
        y_index = header_row.index(headerY)
        z_index = header_row.index(headerZ)
        
        for row_idx in range(1, sheet.nrows):  # Start from the second row, assuming first row is header
          values = sheet.row_values(row_idx)
          try:
            x, y, z = map(float, [values[x_index], values[y_index], values[z_index]])
            transformationsList.append([x, y, z])
          except:
            # If there was an error reading the values, break out because we can't/shouldn't
            # perform the playback if the transformation data is corrupt or missing.
            slicer.util.warningDisplay(f"An error was encountered while reading the {fileExtension} file: "
                                     f"{fileName}",
                                     "Validation Error")
            break


      if len(transformationsList) == numImages:
        return transformationsList
      else:
        # Extension will not create transforms nodes if the number of cine images and
        # the number of rows in the transforms file are not equal
        slicer.util.warningDisplay(f"Error loading transforms file. Ensure proper formatting and matching number of transforms to cine images",
                           "Validation Error")
        
        return None
  
  def createTransformNodesFromTransformData(self, shNode, transforms, numImages):
    """
    For every image and it's matching transformation, create a transform node which will hold
    the transformation data for that image wthin 3D Slicer. Place them in a sequence node.
    :param shNode: node representing the subject hierarchy
    :param transforms: list of transforms extrapolated from the transforms .csv file
    :param numImages: number of 2D images loaded into 3D Slicer
    """
    # NOTE: This represents a node within the MRML scene, not within the subject hierarchy
    transformsSequenceNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSequenceNode",
                                                                "Transform Nodes Sequence")

    # Create a progress/loading bar to display the progress of the node creation process
    progressDialog = qt.QProgressDialog("Applying Transformation", "Cancel",
                                        0, numImages)
    progressDialog.minimumDuration = 0

    # 3D Slicer works with 4x4 transform matrices internally
    LPSToRASMatrix = vtk.vtkMatrix4x4()
    LPSToRASMatrix.SetElement(0, 0, -1)
    LPSToRASMatrix.SetElement(1, 1, -1)

    # NOTE: It is very important that we loop using the number of 2D images loaded, versus the size
    # of the transforms array/list. This is because we may provide a CSV with more transforms than
    # needed, but we only need to create as many transform nodes as there are 2D images.
    for i in range(numImages):
      # If the 'Cancel' button was pressed, we want to return to a default state
      if progressDialog.wasCanceled:
        # Remove sequence node
        shNode.RemoveNode(transformsSequenceNode)
        return None

      # 3D Slicer uses the RAS (Right, Anterior, Superior) basis for their coordinate system.
      # However, the transformation data we use was generated outside of 3D Slicer, using DICOM
      # images, which corresponds to the LPS (Left, Posterier, Superior) basis. In order to use
      # this data, we must convert it from LPS to RAS, in order to correctly transform the images
      # we load into 3D Slicer. See the following links for more detail:
      # https://www.slicer.org/wiki/Coordinate_systems#Anatomical_coordinate_system
      # https://github.com/Slicer/Slicer/blob/main/Libs/MRML/Core/vtkITKTransformConverter.h#L246
      # This is a simple conversion. It can be mathematically represented as:
      # /ΔLR\   /-1  0  0  0\   /X\
      # |ΔPA| = | 0 -1  0  0| * |Y|
      # |ΔIS|   | 0  0  1  0|   |Z|
      # \ 0 /   \ 0  0  0  1/   \0/
      # Where X, Y, and Z represent the transformation in LPS.

      # Convert transform from LPS to RAS
      currentTransform = transforms[i]
      currentTransform.append(0) # Needs to be 4x1 to multiply with a 4x4
      convertedTransform = [0, 0, 0, 0]
      LPSToRASMatrix.MultiplyPoint(currentTransform, convertedTransform)

      # Create a transform matrix from the converted transform
      transformMatrix = vtk.vtkMatrix4x4()
      transformMatrix.SetElement(0, 3, convertedTransform[0])  # LR translation
      transformMatrix.SetElement(1, 3, convertedTransform[1])  # PA translation
      transformMatrix.SetElement(2, 3, convertedTransform[2])  # IS translation

      # Create a LinearTransform node to hold our transform matrix
      transformNode = \
             slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLinearTransformNode", f"Transform {i + 1}")
      transformNode.ApplyTransformMatrix(transformMatrix)

      # Add the transform node to the transforms sequence node
      transformsSequenceNode.SetDataNodeAtValue(transformNode, str(i))
      # Remove the transform node
      transformNodeID = shNode.GetItemByDataNode(transformNode)
      shNode.RemoveItem(transformNodeID)

      # Update how far we are in the progress bar
      progressDialog.setValue(i + 1)

      # This render step is needed for the progress bar to visually update in the GUI
      slicer.util.forceRenderAllViews()
      slicer.app.processEvents()

    print(f"{numImages} transforms were loaded into 3D Slicer as transform nodes")
    return transformsSequenceNode

  def clearSliceForegrounds(self):
    """
    Clear each slice view from having anything visible in the foreground. This often happens
    inadvertently when using loadVolume() with "show" set to False.
    """
    layoutManager = slicer.app.layoutManager()
    for viewName in layoutManager.sliceViewNames():
      layoutManager.sliceWidget(viewName).mrmlSliceCompositeNode().SetForegroundVolumeID("None")

  def visualize(self, sequenceBrowser, sequenceNode2DImages, segmentationLabelMapID,
              sequenceNodeTransforms, opacity, overlayAsOutline, overlayThickness,
              show=False, customParamNode=None, deformedMaskSequenceNode=None, transformType="Translation"):
    """
    Visualizes the image data (2D images and 3D segmentation overlay) within the slice views and
    enables the alignment of the 3D segmentation label map according to the transformation data.

    :param sequenceBrowser: sequence browser node controlling playback
    :param sequenceNode2DImages: sequence node of the 2D images
    :param segmentationLabelMapID: subject-hierarchy ID (not a node) of the segmentation label map
    :param sequenceNodeTransforms: per-frame transforms; None in Displacement Field mode
    :param opacity: overlay opacity, 0 to 1
    :param overlayAsOutline: show overlay as outline (True) or filled region (False)
    :param overlayThickness: overlay outline thickness in pixels
    :param show: display the "Current Alignment" corner annotation
    :param customParamNode: the module's CustomParameterNode with current settings
    :param deformedMaskSequenceNode: per-frame deformed masks; used in Displacement Field mode
    :param transformType: "Translation" or "Displacement Field"
    """
    shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
    layoutManager = slicer.app.layoutManager()

    # The proxy image node represents the current selected image within the sequence
    proxy2DImageNode = sequenceBrowser.GetProxyNode(sequenceNode2DImages)
    # The proxy transform node represents the current selected transform within the sequence
    proxyTransformNode = sequenceBrowser.GetProxyNode(sequenceNodeTransforms) if sequenceNodeTransforms else None
    labelMapNode = shNode.GetItemDataNode(segmentationLabelMapID)

    displayNode = labelMapNode.GetDisplayNode()
    if displayNode:
      # Ensure the color node is properly set and updated
      colorNode = displayNode.GetColorNode()
      if colorNode:
        # Force the color node to be re-applied
        displayNode.SetAndObserveColorNodeID(colorNode.GetID())
        colorNode.Modified()
        

      displayNode.SetSliceIntersectionThickness(overlayThickness)
      
      # Force the display node to update
      displayNode.Modified()


    if proxy2DImageNode.GetImageData().GetDataDimension() == 2:
      sliceWidget = self.getSliceWidget(layoutManager, proxy2DImageNode)

      name = None
      fitSlice = None
      if sliceWidget is not None:
        name = sliceWidget.sliceViewName
          
        sliceCompositeNode = sliceWidget.mrmlSliceCompositeNode()

        volumesLogic = slicer.modules.volumes.logic()
        
        # Checks if the current slice node is not showing an image
        fitSlice = False
        if sliceCompositeNode.GetLabelVolumeID() is None:
          fitSlice = True
        
        sliceCompositeNode.SetLabelVolumeID(labelMapNode.GetID())
        sliceCompositeNode.SetLabelOpacity(opacity)
        
        sliceCompositeNode.SetBackgroundVolumeID(labelMapNode.GetID())
        
        # Get the current slice node
        sliceNode = sliceWidget.mrmlSliceNode()

        # Display the label map overlay as an outline
        sliceNode.SetUseLabelOutline(overlayAsOutline)

        # Set the background volume for the current slice view
        sliceCompositeNode.SetBackgroundVolumeID(proxy2DImageNode.GetID())
        
        sliceNode.SetSliceVisible(True)
        # Jump this slice view to the depth where the 2D image actually lives in RAS space.
        # GetOrigin() returns the RAS position of voxel [0,0,0] — any point on the image plane
        # has the same depth, so the origin is all we need.
        origin = proxy2DImageNode.GetOrigin()
        sliceNode.JumpSlice(origin[0], origin[1], origin[2])

      # Make the 3D segmentation visible in the 3D view
      tmpIdList = vtk.vtkIdList() # The nodes you want to display need to be in a vtkIdList
      tmpIdList.InsertNextId(segmentationLabelMapID)
      threeDViewNode = layoutManager.activeMRMLThreeDViewNode()
      shNode.ShowItemsInView(tmpIdList, threeDViewNode)


      # Ensure 3D viewer properly reflects any color table changes
      if threeDViewNode:
        # Force update any volume rendering display nodes for the 3D view
        labelMapNode = shNode.GetItemDataNode(segmentationLabelMapID)
        if labelMapNode:
          # Update the main display node
          displayNode = labelMapNode.GetDisplayNode()
          if displayNode:
            displayNode.Modified()
              
            # UPDATE COLOUR
            volumeRenderingLogic = slicer.modules.volumerendering.logic()
            volumeRenderingDisplayNode = volumeRenderingLogic.GetFirstVolumeRenderingDisplayNode(labelMapNode)

            if volumeRenderingDisplayNode is None:
                volumeRenderingDisplayNode = volumeRenderingLogic.CreateDefaultVolumeRenderingNodes(labelMapNode)

            # Toggle visibility to force Slicer to re-sync transfer functions from the updated color node
            volumeRenderingDisplayNode.SetVisibility(False)
            slicer.app.processEvents()
            volumeRenderingDisplayNode.SetVisibility(True)

            
            # Force visibility update to trigger refresh
            wasVisible = volumeRenderingDisplayNode.GetVisibility()
            volumeRenderingDisplayNode.SetVisibility(False)
            slicer.app.processEvents()
            volumeRenderingDisplayNode.SetVisibility(wasVisible)
            
          # Update all display nodes including volume rendering
          for displayNodeIndex in range(labelMapNode.GetNumberOfDisplayNodes()):
            volumeDisplayNode = labelMapNode.GetNthDisplayNode(displayNodeIndex)
            if volumeDisplayNode:
              volumeDisplayNode.Modified()
              if volumeDisplayNode.IsA("vtkMRMLVolumeRenderingDisplayNode"):
                # Update volume rendering to reflect color changes
                volumeProperty = volumeDisplayNode.GetVolumePropertyNode()
                if volumeProperty:
                  volumeProperty.Modified()
          
          # Force the label map node itself to update
          labelMapNode.Modified()
          
          # Force 3D view to re-render
          layoutManager = slicer.app.layoutManager()
          if layoutManager:
            for threeDViewIndex in range(layoutManager.threeDViewCount):
              threeDWidget = layoutManager.threeDWidget(threeDViewIndex)
              if threeDWidget and threeDWidget.threeDView():
                threeDWidget.threeDView().forceRender()

      # If the sliceNode is now showing an image, fit the slice view to the current background image   
      if fitSlice:
        sliceWidget.fitSliceToBackground()
      
      # Preserve previous slices
      # If a background node for the specified orientation exists, update it with the current slice
      # Otherwise, create a new background node and set it as the background for the specified orientation
      
      if name in self.backgrounds:
        background = getattr(self, name.lower() + 'Background')
        if background is None:
          # Create a new background node for the orientation
          setattr(self, name.lower() + 'Background', volumesLogic.CloneVolume(slicer.mrmlScene,
                  proxy2DImageNode, f"{proxy2DImageNode.GetAttribute('Sequences.BaseName')}"))
        else:
          # Background exists, just replace the data to represent the next image in the sequence
          background.SetAndObserveImageData(proxy2DImageNode.GetImageData())
          # Sync background node geometry to current frame
          background.SetOrigin(proxy2DImageNode.GetOrigin())
          background.SetSpacing(proxy2DImageNode.GetSpacing())
          ijkToRASMatrix = vtk.vtkMatrix4x4()
          proxy2DImageNode.GetIJKToRASDirectionMatrix(ijkToRASMatrix)
          background.SetIJKToRASDirectionMatrix(ijkToRASMatrix)
          background.SetAttribute("Sequences.BaseName", proxy2DImageNode.GetAttribute("Sequences.BaseName"))
      
      # Add the image name to the slice view background variable
      if name is not None:
        currentSlice = getattr(self, name.lower() + 'Background')
        currentSlice.SetName(proxy2DImageNode.GetAttribute('Sequences.BaseName'))
      
      # Update only the matching view for this frame's image.
      # All other views are left untouched — they keep their last frame,
      # which is what lets you see continuous motion in each orientation's view.
      for color in self.backgrounds:
        compositeNode = slicer.mrmlScene.GetNodeByID(f"vtkMRMLSliceCompositeNode{color}")
        sliceViewWindow = slicer.app.layoutManager().sliceWidget(color).sliceView()

        if color == name:  # this is the view that owns this orientation
          currentSlice = getattr(self, color.lower() + 'Background')
          if currentSlice is not None:
            compositeNode.SetBackgroundVolumeID(currentSlice.GetID())
            compositeNode.SetLabelVolumeID(labelMapNode.GetID())
            sliceViewWindow.cornerAnnotation().ClearAllTexts()
            imageFileNameText = currentSlice.GetAttribute('Sequences.BaseName')
            if imageFileNameText:
              sliceViewWindow.cornerAnnotation().SetText(0, imageFileNameText)

      
      for color in self.backgrounds:
        sliceViewWindow = slicer.app.layoutManager().sliceWidget(color).sliceView()
        if sliceViewWindow.cornerAnnotation().HasObserver(vtk.vtkCommand.ModifiedEvent):
          sliceViewWindow.cornerAnnotation().RemoveAllObservers()
        if sliceViewWindow.cornerAnnotation().HasObserver(vtk.vtkCornerAnnotation.UpperLeft):
          sliceViewWindow.cornerAnnotation().RemoveAllObservers()

      # Ensure "Current Alignment" text is displayed in the slice view corner only when required
      if show:
        if sliceWidget is not None:
          sliceView = sliceWidget.sliceView()
          sliceView.cornerAnnotation().SetText(vtk.vtkCornerAnnotation.UpperLeft, "Current Alignment")
      
      self._applyTransformToLabelMap(
          labelMapNode, transformType, proxyTransformNode,
          sequenceBrowser, deformedMaskSequenceNode
      )


      # Render changes
      # Force display node to update first
      displayNode = labelMapNode.GetDisplayNode()
      if displayNode:
        displayNode.Modified()
      labelMapNode.Modified()
      slicer.util.forceRenderAllViews()
      slicer.app.processEvents()

    else:
      sliceWidgets = self.getSliceWidgets(layoutManager, proxy2DImageNode)
      for sliceWidget in sliceWidgets: 
        name = None
        fitSlice = None
        if sliceWidget is not None:
          name = sliceWidget.sliceViewName
            
          sliceCompositeNode = sliceWidget.mrmlSliceCompositeNode()

          volumesLogic = slicer.modules.volumes.logic()
          
          # Checks if the current slice node is not showing an image
          fitSlice = False
          if sliceCompositeNode.GetLabelVolumeID() is None:
            fitSlice = True
          
          sliceCompositeNode.SetLabelVolumeID(labelMapNode.GetID())
          sliceCompositeNode.SetLabelOpacity(opacity)
          
          sliceCompositeNode.SetBackgroundVolumeID(labelMapNode.GetID())
          
          # Get the current slice node
          sliceNode = sliceWidget.mrmlSliceNode()

          # Display the label map overlay as an outline
          sliceNode.SetUseLabelOutline(overlayAsOutline)

          # Set the background volume for the current slice view
          sliceCompositeNode.SetBackgroundVolumeID(proxy2DImageNode.GetID())

          self._applyTransformToLabelMap(
              labelMapNode, transformType, proxyTransformNode,
              sequenceBrowser, deformedMaskSequenceNode
          )

          
          sliceNode.SetSliceVisible(self.showSlicesIn3D)

        # Make the 3D segmentation visible in the 3D view
        tmpIdList = vtk.vtkIdList() # The nodes you want to display need to be in a vtkIdList
        tmpIdList.InsertNextId(segmentationLabelMapID)
        threeDViewNode = layoutManager.activeMRMLThreeDViewNode()
        shNode.ShowItemsInView(tmpIdList, threeDViewNode)


        # Ensure 3D viewer properly reflects any color table changes
        if threeDViewNode:
          # Force update any volume rendering display nodes for the 3D view
          labelMapNode = shNode.GetItemDataNode(segmentationLabelMapID)
          if labelMapNode:
            # Update the main display node
            displayNode = labelMapNode.GetDisplayNode()
            if displayNode:
              displayNode.Modified()
              
            # Force volume rendering to update colors
            volumeRenderingLogic = slicer.modules.volumerendering.logic()
            volumeRenderingDisplayNode = volumeRenderingLogic.GetFirstVolumeRenderingDisplayNode(labelMapNode)
            
            if volumeRenderingDisplayNode:
              # Force volume rendering to refresh with new color table
              volumeRenderingDisplayNode.Modified()
              volumePropertyNode = volumeRenderingDisplayNode.GetVolumePropertyNode()
              if volumePropertyNode:
                volumePropertyNode.Modified()
              
              # Force visibility update to trigger refresh
              wasVisible = volumeRenderingDisplayNode.GetVisibility()
              volumeRenderingDisplayNode.SetVisibility(False)
              slicer.app.processEvents()
              volumeRenderingDisplayNode.SetVisibility(wasVisible)
              
            # Update all display nodes including volume rendering
            for displayNodeIndex in range(labelMapNode.GetNumberOfDisplayNodes()):
              volumeDisplayNode = labelMapNode.GetNthDisplayNode(displayNodeIndex)
              if volumeDisplayNode:
                volumeDisplayNode.Modified()
                if volumeDisplayNode.IsA("vtkMRMLVolumeRenderingDisplayNode"):
                  # Update volume rendering to reflect color changes
                  volumeProperty = volumeDisplayNode.GetVolumePropertyNode()
                  if volumeProperty:
                    volumeProperty.Modified()
            
            # Force the label map node itself to update
            labelMapNode.Modified()
            
            # Force 3D view to re-render
            layoutManager = slicer.app.layoutManager()
            if layoutManager:
              for threeDViewIndex in range(layoutManager.threeDViewCount):
                threeDWidget = layoutManager.threeDWidget(threeDViewIndex)
                if threeDWidget and threeDWidget.threeDView():
                  threeDWidget.threeDView().forceRender()



        # If the sliceNode is now showing an image, fit the slice view to the current background image   
        if fitSlice:
          sliceWidget.fitSliceToBackground()
        
        # Preserve previous slices
        # If a background node for the specified orientation exists, update it with the current slice
        # Otherwise, create a new background node and set it as the background for the specified orientation
        
        if name in self.backgrounds:
          background = getattr(self, name.lower() + 'Background')
          if background is None:
            # Create a new background node for the orientation
            setattr(self, name.lower() + 'Background', volumesLogic.CloneVolume(slicer.mrmlScene,
                    proxy2DImageNode, f"{proxy2DImageNode.GetAttribute('Sequences.BaseName')}"))
          else:
            # Background exists, just replace the data to represent the next image in the sequence
            background.SetAndObserveImageData(proxy2DImageNode.GetImageData())
            background.SetAttribute("Sequences.BaseName", proxy2DImageNode.GetAttribute("Sequences.BaseName"))
        
        # Add the image name to the slice view background variable
        if name is not None:
          currentSlice = getattr(self, name.lower() + 'Background')
          currentSlice.SetName(proxy2DImageNode.GetAttribute('Sequences.BaseName'))

        # Set the background volumes for each orientation, if they exist
        for color in self.backgrounds:
          sliceViewWindow = slicer.app.layoutManager().sliceWidget(color).sliceView()
          sliceViewWindow.cornerAnnotation().RemoveAllObservers()
          currentSlice = getattr(self, color.lower() + 'Background')
          sliceViewWindow.cornerAnnotation().ClearAllTexts()
          # Add desired text to slice views that have a background node
          if currentSlice is not None:
            slicer.mrmlScene.GetNodeByID(f"vtkMRMLSliceCompositeNode{color}").SetBackgroundVolumeID(currentSlice.GetID())
            imageFile = slicer.mrmlScene.GetNodeByID(f"vtkMRMLSliceCompositeNode{color}").GetNodeReference('backgroundVolume') is not None
            if imageFile:
              imageFileNameText = slicer.mrmlScene.GetNodeByID(f"vtkMRMLSliceCompositeNode{color}").GetNodeReference('backgroundVolume').GetAttribute('Sequences.BaseName')
              # Place "Current Alignment" text in the slice view corner
              sliceViewWindow = slicer.app.layoutManager().sliceWidget(color).sliceView()
              sliceViewWindow.cornerAnnotation().SetText(0, imageFileNameText)
        
        for color in self.backgrounds:
          sliceViewWindow = slicer.app.layoutManager().sliceWidget(color).sliceView()
          if sliceViewWindow.cornerAnnotation().HasObserver(vtk.vtkCommand.ModifiedEvent):
            sliceViewWindow.cornerAnnotation().RemoveAllObservers()
          if sliceViewWindow.cornerAnnotation().HasObserver(vtk.vtkCornerAnnotation.UpperLeft):
            sliceViewWindow.cornerAnnotation().RemoveAllObservers()

        # Render changes
        # Force display node to update first
        displayNode = labelMapNode.GetDisplayNode()
        if displayNode:
          displayNode.Modified()
        labelMapNode.Modified()
        slicer.util.forceRenderAllViews()
        slicer.app.processEvents()

  def _applyTransformToLabelMap(self, labelMapNode, transformType,
                               proxyTransformNode, sequenceBrowser,
                               deformedMaskSequenceNode):
    """
    Applies the appropriate transform to the label map node depending on the
    transform type selected by the user.
    For Translation: links the label map to the current proxy transform node.
    For Displacement Field: directly updates the label map's image data from
    the current deformed mask proxy node, and clears any transform link.
    """
    if transformType == "Translation":
        if proxyTransformNode is not None:
            labelMapNode.SetAndObserveTransformNodeID(proxyTransformNode.GetID())
    elif transformType == "Displacement Field":
        if deformedMaskSequenceNode is not None:
            proxyDeformedMaskNode = sequenceBrowser.GetProxyNode(deformedMaskSequenceNode)
            if proxyDeformedMaskNode is not None:
                labelMapNode.SetAndObserveImageData(proxyDeformedMaskNode.GetImageData())
                labelMapNode.SetOrigin(proxyDeformedMaskNode.GetOrigin())
                labelMapNode.SetSpacing(proxyDeformedMaskNode.GetSpacing())
                ijkToRAS = vtk.vtkMatrix4x4()
                proxyDeformedMaskNode.GetIJKToRASDirectionMatrix(ijkToRAS)
                labelMapNode.SetIJKToRASDirectionMatrix(ijkToRAS)
                labelMapNode.SetAndObserveTransformNodeID(None)

  def visualizeImagesOnly(self, sequenceBrowser, sequenceNode2DImages):
    """
    Simplified visualization for cine images only — no segmentation, no transforms.
    """
    if sequenceBrowser is None or sequenceNode2DImages is None:
        return
    
    layoutManager = slicer.app.layoutManager()
    proxy2DImageNode = sequenceBrowser.GetProxyNode(sequenceNode2DImages)
    if proxy2DImageNode is None:
        return
    
    imageData = proxy2DImageNode.GetImageData()
    if imageData is None:
        return
    
     # Check if image is 2D or 3D and handle accordingly
    if imageData.GetDataDimension() == 2:
        # 2D image — show in the matching orientation view only
        sliceWidget = self.getSliceWidget(layoutManager, proxy2DImageNode)
        if sliceWidget is None:
            return

        sliceCompositeNode = sliceWidget.mrmlSliceCompositeNode()
        name = sliceWidget.sliceViewName
        volumesLogic = slicer.modules.volumes.logic()
        background = getattr(self, name.lower() + 'Background')
        if background is None:
            newBackground = volumesLogic.CloneVolume(slicer.mrmlScene, proxy2DImageNode,
                                    proxy2DImageNode.GetAttribute('Sequences.BaseName'))
            setattr(self, name.lower() + 'Background', newBackground)
            background = newBackground
        else:
            background.SetAndObserveImageData(imageData)
            
        sliceCompositeNode.SetBackgroundVolumeID(background.GetID())
        sliceNode = sliceWidget.mrmlSliceNode()
        origin = proxy2DImageNode.GetOrigin()
        sliceNode.JumpSlice(origin[0], origin[1], origin[2])
        sliceWidget.sliceLogic().FitSliceToAll()

    else:
        # 3D image — show in all slice views
        for name in layoutManager.sliceViewNames():
          sliceWidget = layoutManager.sliceWidget(name)
          if sliceWidget is None:
              continue
          sliceCompositeNode = sliceWidget.mrmlSliceCompositeNode()
          sliceCompositeNode.SetBackgroundVolumeID(proxy2DImageNode.GetID())
          sliceWidget.sliceLogic().FitSliceToAll()

    slicer.util.forceRenderAllViews()
    slicer.app.processEvents()

  def centerOnSeg(self, originalSegNode):
    """
    Centers all slice views on the centroid of the segmentation mask.
    Call this after all visualization is complete.
    """
    try:
        # Read the segmentation volume as a numpy array
        labelArray = arrayFromVolume(originalSegNode)
        # Pick which structure to center on: the label with the most voxels.
        # Averaging across ALL labels lands the point in the gap between separate
        # structures, so we isolate one structure first.
        labels = np.unique(labelArray)
        labels = labels[labels != 0]          # drop background
        if len(labels) == 0:
            print("centerOnSeg: no non-zero voxels found, skipping.")
            return

        largestLabel = None
        largestCount = 0
        for label in labels:
            count = np.count_nonzero(labelArray == label)
            if count > largestCount:
                largestCount = count
                largestLabel = label

        # Centroid of ONLY the largest structure's voxels
        nonZeroIndices = np.argwhere(labelArray == largestLabel)
        centerIJK = nonZeroIndices.mean(axis=0)
        i, j, k = np.round(centerIJK).astype(int)

        # Get the matrix that converts IJK voxel coordinates to RAS world coordinates
        # RAS is the coordinate system Slicer uses for physical space (in mm)
        ijkToRAS = vtk.vtkMatrix4x4()
        originalSegNode.GetIJKToRASMatrix(ijkToRAS)
        ijkPoint = [centerIJK[2], centerIJK[1], centerIJK[0], 1]
        rasPoint = ijkToRAS.MultiplyPoint(ijkPoint)

        # Move all slice views to the computed RAS point
        layoutManager = slicer.app.layoutManager()
        for name in layoutManager.sliceViewNames():
            sliceNode = slicer.mrmlScene.GetNodeByID(f'vtkMRMLSliceNode{name}')
            sliceNode.JumpSlice(rasPoint[0], rasPoint[1], rasPoint[2])

    except Exception as e:
        print(f"centerOnSeg failed: {e}")
  
  def getSliceWidget(self, layoutManager, imageNode):
    """
    This function helps to determine the slice widget that corresponds to the orientation of the
    provided image. (i.e. the slice widget that would display the image)
    :param layoutManager: node representing the MRML layout manager
    :param imageNode: node representing the 2D image
    """
    
    def get_anatomical_orientation(image):
      """
      Helper function for fixing images with incorrect anatomical orientation.
      Determine the anatomical orientation of an image based on its direction cosines.
      """
      direction = image.GetDirection()
      anatomical_labels = ['R', 'A', 'I', 'L', 'P', 'S']
      orientation = []

      # Determine the dominant direction for each axis
      for axis in range(3):
        # Extract the direction vector for the current axis
        vector = direction[axis::3]
        # Determine the index of the dominant direction
        max_index = max(range(3), key=lambda i: abs(vector[i]))
        # Append the corresponding anatomical label
        orientation.append(anatomical_labels[max_index + (3 if vector[max_index] < 0 else 0)])

      return ''.join(orientation)

    def reorient_image(image, orientation):
      """
      Helper function for fixing images orientation.
      Reorient the image based on the anatomical orientation.
      """
      if image.GetSize()[0] == 1:
        # Single-slice in x-direction, check for sagittal, coronal, or axial
        if orientation[0] in ('L', 'R'):
          return sitk.DICOMOrient(image, 'PIR')  # Sagittal
        elif orientation[0] in ('A', 'P'):
          return sitk.DICOMOrient(image, 'LIA')  # Coronal
        else:
          return sitk.DICOMOrient(image, 'LPS')  # Axial
      elif image.GetSize()[1] == 1:
        # Single-slice in y-direction, check for sagittal, coronal, or axial
        if orientation[1] in ('L', 'R'):
          return sitk.DICOMOrient(image, 'PIR')  # Sagittal
        elif orientation[1] in ('A', 'P'):
          return sitk.DICOMOrient(image, 'LIA')  # Coronal
        else:
          return sitk.DICOMOrient(image, 'LPS')  # Axial
      return image
  
    # Determine the orientation of the image
    sitk_image = sitkUtils.PullVolumeFromSlicer(imageNode)
    if sitk_image.GetSize()[2] != 1:
      orientation = get_anatomical_orientation(sitk_image)
      reoriented_image = reorient_image(sitk_image, orientation)
      imageNode = sitkUtils.PushVolumeToSlicer(reoriented_image, None, name=imageNode.GetName())
    tmpMatrix = vtk.vtkMatrix4x4()
    if imageNode is not None:
      imageNode.GetIJKToRASMatrix(tmpMatrix)
      scanOrder = imageNode.ComputeScanOrderFromIJKToRAS(tmpMatrix)

      if scanOrder == "LR" or scanOrder == "RL":
        imageOrientation = "Sagittal"
      elif scanOrder == "AP" or scanOrder == "PA":
        imageOrientation = "Coronal"
      elif scanOrder == "IS" or scanOrder == "SI":
        imageOrientation = "Axial"
      else:
        slicer.util.warningDisplay(
          f"Unexpected image scan order '{scanOrder}'. The image could not be displayed.",
          "Orientation Error")
        return None

      # Find the slice widget that has the same orientation as the image
      sliceWidget = None
      for name in layoutManager.sliceViewNames():
        if layoutManager.sliceWidget(name).sliceOrientation == imageOrientation:
          sliceWidget = layoutManager.sliceWidget(name)

      if not sliceWidget:
        slicer.util.warningDisplay(
          f"No slice view with the {imageOrientation} orientation was found. "
          f"The image could not be displayed.",
          "Orientation Error")
        return None

      return sliceWidget

  def getSliceWidgets(self, layoutManager, imageNode):
    """
    This function helps to determine the slice widgets that corresponds to the orientation of the
    provided image. (i.e. the slice widget that would display the image)
    :param layoutManager: node representing the MRML layout manager
    :param imageNode: node representing the 3D image
    """
    sliceWidgets = []
    for name in layoutManager.sliceViewNames():
        widget = layoutManager.sliceWidget(name)
        if widget.sliceOrientation in ("Axial", "Sagittal", "Coronal"):
            sliceWidgets.append(widget)
    return sliceWidgets