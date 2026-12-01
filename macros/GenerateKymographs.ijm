// Generate one kymograph per microtubule ROI and save the ROI set and length table.
macro "GenerateKymographs [U]" {
    pixel_size = 0.089; // µm per pixel
    title = getTitle();
    outDir = getDirectory("Choose folder to save kymographs");
    if (outDir == "") exit("No folder selected.");
    nRoiCount = roiManager("count");
    if (nRoiCount == 0) exit("ROI Manager empty");
    run("Clear Results");
    for (i=0; i<nRoiCount; i++) {
        roiManager("select", i);
        roiManager("Rename", "" + (i+1));
        run("Measure");
        length_px = getResult("Length", i);
        setResult("Movie", i, title);
        setResult("MT_ID", i, i+1);
        setResult("MT_Length_px", i, length_px);
        setResult("MT_Length_um", i, length_px * pixel_size);
        run("Reslice [/]...", "slice=1.000 start=Top");
        kymoName = title + "_MT" + (i+1) + "_kymograph.tif";
        saveAs("Tiff", outDir + kymoName);
        close();
    }
    updateResults();
    roiManager("Save", outDir + title + "_MT_ROIs.zip");
    saveAs("Results", outDir + title + "_MT_lengths.csv");
    roiManager("Reset");
    print("Kymographs generated and MT lengths saved.");
}
