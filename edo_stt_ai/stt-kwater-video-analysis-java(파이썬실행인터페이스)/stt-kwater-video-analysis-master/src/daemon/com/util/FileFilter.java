package daemon.com.util;

import java.io.File;
import java.io.FilenameFilter;
import java.util.regex.Pattern;

public class FileFilter implements FilenameFilter {

    private String filter;
    
    public FileFilter(String filter) {
        this.filter = filter;
    }
    
    public boolean accept(File dir, String name) {
        String filter = this.filter
            .replaceAll("\\.", "\\\\.")
            .replaceAll("\\$", "\\\\$")
            .replaceAll("\\+", "\\\\+")
            .replaceAll("\\(", "\\\\(")
            .replaceAll("\\)", "\\\\)")
            .replaceAll("\\{", "\\\\{")
            .replaceAll("\\}", "\\\\}")
            .replaceAll("\\[", "\\\\[")
            .replaceAll("\\]", "\\\\]")
            .replaceAll("\\^", "\\\\^")
            .replaceAll("\\*", ".*")
            .replaceAll("\\?", ".");
        
        return Pattern.matches(filter, name);
    }
    
}
