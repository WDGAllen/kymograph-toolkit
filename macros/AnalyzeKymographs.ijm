// Geometry-only kymograph trace analysis (macro [W] supplied in the user's notes).
// This version writes trace geometry, polarity consensus and boundary flags.
macro "Analyze_Kymograph_Traces_Polarity_Streamlined [W]" {
    pixel_size = 0.089;
    frame_interval = 0.1;
    kymoTitle = getTitle(); img_w = getWidth(); img_h = getHeight();
    outDir = getDirectory("Choose folder for analysis output");
    if (outDir == "") exit("No folder selected.");
    nRoiCount = roiManager("count");
    if (nRoiCount == 0) exit("ROI Manager empty.");
    setBatchMode(true);
    total_kymo_displacement_px = 0;
    for (index=0; index<nRoiCount; index++) {
        roiManager("select", index); getSelectionCoordinates(x, y);
        if (y[0] <= y[y.length-1]) { x_start=x[0]; x_end=x[x.length-1]; }
        else { x_start=x[x.length-1]; x_end=x[0]; }
        total_kymo_displacement_px += x_end-x_start;
    }
    roiManager("deselect");
    consensus_positive = 0;
    if (total_kymo_displacement_px >= 0) consensus_positive = 1;
    run("Clear Results");
    for (index=0; index<nRoiCount; index++) {
        roiManager("select", index); run_id_str=String.pad(index+1, 3); roiManager("rename", run_id_str);
        getSelectionCoordinates(x, y);
        if (y[0] <= y[y.length-1]) { x_start=x[0]; y_start=y[0]; x_end=x[x.length-1]; y_end=y[y.length-1]; }
        else { x_start=x[x.length-1]; y_start=y[y.length-1]; x_end=x[0]; y_end=y[0]; }
        run_length_px=x_end-x_start; run_length_um=run_length_px*pixel_size;
        run_time_frames=y_end-y_start; run_time_s=run_time_frames*frame_interval;
        binds_within=1;
        if (x_start<=0 || x_start>=img_w-1 || y_start<=0 || y_start>=img_h-1) binds_within=0;
        releases_within=1;
        if (x_end<=0 || x_end>=img_w-1 || y_end<=0 || y_end>=img_h-1) releases_within=0;
        align_with_consensus=0;
        if (total_kymo_displacement_px==0) align_with_consensus=1;
        else if (total_kymo_displacement_px>0 && run_length_px>=0) align_with_consensus=1;
        else if (total_kymo_displacement_px<0 && run_length_px<=0) align_with_consensus=1;
        setResult("Run_ID",index,run_id_str); setResult("Kymo_ID",index,kymoTitle);
        setResult("Kymo_X",index,img_w); setResult("Kymo_Y",index,img_h);
        setResult("X_Start",index,x_start); setResult("Y_Start",index,y_start);
        setResult("X_End",index,x_end); setResult("Y_End",index,y_end);
        setResult("Length_px",index,run_length_px); setResult("Length_um",index,run_length_um);
        setResult("Time_frames",index,run_time_frames); setResult("Time_s",index,run_time_s);
        setResult("Binds_Within",index,binds_within); setResult("Releases_Within",index,releases_within);
        setResult("Consensus_Pos",index,consensus_positive); setResult("Align_Consensus",index,align_with_consensus);
    }
    updateResults(); saveAs("Results",outDir+kymoTitle+"_detailed_traces.csv");
    roiManager("Save",outDir+kymoTitle+"_renamed_events.zip");
    roiManager("Reset"); run("Clear Results"); setBatchMode(false);
    print("Analysis complete. Detailed trace metrics exported successfully.");
}
