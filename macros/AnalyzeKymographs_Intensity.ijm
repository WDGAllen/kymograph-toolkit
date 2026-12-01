// Intensity-enabled kymograph trace analysis macro [Q].
macro "Analyze_Kymograph_Traces_Polarity_Streamlined_Intensities [Q]" {

    // Calibration settings
    pixel_size = 0.089;
    frame_interval = 0.1;

    // Get active image details
    kymoTitle = getTitle();
    img_w = getWidth();
    img_h = getHeight();

    // Directory selection and safety check
    outDir = getDirectory("Choose folder for analysis output");
    if(outDir=="") exit("No folder selected.");

    nRoiCount = roiManager("count");
    if(nRoiCount==0) exit("ROI Manager empty.");

    // Freeze the GUI to prevent FlatLaf AWT thread crashes
    setBatchMode(true);

    // -------------------------------------------------------------------------
    // PASS 1: Calculate the cumulative net displacement to establish consensus
    // -------------------------------------------------------------------------
    total_kymo_displacement_px = 0;

    for(index=0; index<nRoiCount; index++) {
        roiManager("select", index);
        getSelectionCoordinates(x, y);

        // Orient start/end by time (Y dimension)
        if (y[0] <= y[y.length-1]) {
            x_start = x[0];
            x_end = x[x.length-1];
        } else {
            x_start = x[x.length-1];
            x_end = x[0];
        }
        total_kymo_displacement_px += (x_end - x_start);
    }

    // Clear selection state before moving to pass 2
    roiManager("deselect");

    // Assign consensus polarity flag
    consensus_positive = 0;
    if (total_kymo_displacement_px >= 0) {
        consensus_positive = 1;
    }

    // -------------------------------------------------------------------------
    // PASS 2: Collect individual metrics and populate the final results
    // -------------------------------------------------------------------------
    run("Clear Results");

    for(index=0; index<nRoiCount; index++) {
        roiManager("select", index);

        // Generate 3-digit padding and rename ROI instantly
        run_id_str = String.pad(index + 1, 3);
        roiManager("rename", run_id_str);

        // Fetch coordinates
        getSelectionCoordinates(x, y);

        // Enforce chronological sorting (Y_Start is always the smaller Y value)
        if (y[0] <= y[y.length-1]) {
            x_start = x[0];  y_start = y[0];
            x_end = x[x.length-1];    y_end = y[y.length-1];
        } else {
            x_start = x[x.length-1];  y_start = y[y.length-1];
            x_end = x[0];    y_end = y[0];
        }

        // Calculate spatial and temporal metrics
        run_length_px = x_end - x_start;
        run_length_um = run_length_px * pixel_size;
        run_time_frames = y_end - y_start;
        run_time_s = run_time_frames * frame_interval;

        // Check boundary conditions (1 = within bulk, 0 = touches edge)
        binds_within = 1;
        if (x_start <= 0 || x_start >= img_w - 1 || y_start <= 0 || y_start >= img_h - 1) {
            binds_within = 0;
        }

        releases_within = 1;
        if (x_end <= 0 || x_end >= img_w - 1 || y_end <= 0 || y_end >= img_h - 1) {
            releases_within = 0;
        }

        // Determine if individual trace aligns with global kymograph consensus
        align_with_consensus = 0;
        if (total_kymo_displacement_px == 0) {
            align_with_consensus = 1;
        } else if (total_kymo_displacement_px > 0 && run_length_px >= 0) {
            align_with_consensus = 1;
        } else if (total_kymo_displacement_px < 0 && run_length_px <= 0) {
            align_with_consensus = 1;
        }

        // Intensity summaries for extended thickened ROIs
        // The line is extended by the same number of pixels as the line width at each end.
        stats_lw5 = measureExtendedTraceIntensity(x_start, y_start, x_end, y_end, 5);
        parts = split(stats_lw5, ",");
        max_intensity_lw5 = parts[0];
        mean_intensity_lw5 = parts[1];

        stats_lw3 = measureExtendedTraceIntensity(x_start, y_start, x_end, y_end, 3);
        parts = split(stats_lw3, ",");
        max_intensity_lw3 = parts[0];
        mean_intensity_lw3 = parts[1];

        stats_lw2 = measureExtendedTraceIntensity(x_start, y_start, x_end, y_end, 2);
        parts = split(stats_lw2, ",");
        max_intensity_lw2 = parts[0];
        mean_intensity_lw2 = parts[1];

        stats_lw1 = measureExtendedTraceIntensity(x_start, y_start, x_end, y_end, 1);
        parts = split(stats_lw1, ",");
        max_intensity_lw1 = parts[0];
        mean_intensity_lw1 = parts[1];

        // Write columns to results table
        setResult("Run_ID", index, run_id_str);
        setResult("Kymo_ID", index, kymoTitle);
        setResult("Kymo_X", index, img_w);
        setResult("Kymo_Y", index, img_h);
        setResult("X_Start", index, x_start);
        setResult("Y_Start", index, y_start);
        setResult("X_End", index, x_end);
        setResult("Y_End", index, y_end);
        setResult("Length_px", index, run_length_px);
        setResult("Length_um", index, run_length_um);
        setResult("Time_frames", index, run_time_frames);
        setResult("Time_s", index, run_time_s);
        setResult("Binds_Within", index, binds_within);
        setResult("Releases_Within", index, releases_within);
        setResult("Consensus_Pos", index, consensus_positive);
        setResult("Align_Consensus", index, align_with_consensus);
        setResult("maximum intensity lw5", index, max_intensity_lw5);
        setResult("maximum intensity lw3", index, max_intensity_lw3);
        setResult("maximum intensity lw2", index, max_intensity_lw2);
        setResult("maximum intensity lw1", index, max_intensity_lw1);
        setResult("mean intensity lw5", index, mean_intensity_lw5);
        setResult("mean intensity lw3", index, mean_intensity_lw3);
        setResult("mean intensity lw2", index, mean_intensity_lw2);
        setResult("mean intensity lw1", index, mean_intensity_lw1);
    }

    updateResults();

    // Save output files
    saveAs("Results", outDir + kymoTitle + "_detailed_intensity_traces.csv");
    roiManager("Save", outDir + kymoTitle + "_renamed_intensity_events.zip");

    // Cleanup
    roiManager("Reset");
    run("Clear Results");

    // Release the GUI back to normal operations
    setBatchMode(false);

}

function measureExtendedTraceIntensity(x1, y1, x2, y2, lineWidth) {
    dx = x2 - x1;
    dy = y2 - y1;
    seg_len = sqrt(dx * dx + dy * dy);

    if (seg_len == 0) {
        return "NaN,NaN";
    }

    ux = dx / seg_len;
    uy = dy / seg_len;

    // Perpendicular unit vector
    px = -uy;
    py = ux;

    // Extend the segment at both ends by the same number of pixels as the chosen line width.
    ext = lineWidth;
    halfW = lineWidth / 2.0;

    sx = x1 - ux * ext;
    sy = y1 - uy * ext;
    ex = x2 + ux * ext;
    ey = y2 + uy * ext;

    xpts = newArray(sx + px * halfW, sx - px * halfW, ex - px * halfW, ex + px * halfW);
    ypts = newArray(sy + py * halfW, sy - py * halfW, ey - py * halfW, ey + py * halfW);

    makeSelection("polygon", xpts, ypts);
    getRawStatistics(nPixels, meanVal, minVal, maxVal, stdVal);
    run("Select None");

    return "" + maxVal + "," + meanVal;
}
