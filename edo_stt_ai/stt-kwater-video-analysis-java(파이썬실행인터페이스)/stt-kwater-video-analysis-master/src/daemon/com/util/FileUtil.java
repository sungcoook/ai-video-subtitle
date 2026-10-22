package daemon.com.util;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.channels.FileChannel;

public class FileUtil {

    public static void fileCopy(String srcFile, String targetPath) {
        fileCopy(new File(srcFile), targetPath);
    }

    public static void fileCopy(File srcFile, String targetPath) {
        File destFile = new File(targetPath);

        if (!new File(destFile.getParent()).exists()) {
            try {
                new File(destFile.getParent()).mkdirs();
            } catch (Exception e) {
                System.out.println("복사할 위치의 경로를 생성할 수 없습니다.");

                return;
            }
        }

        FileInputStream fis = null;
        FileOutputStream fos = null;
        FileChannel in = null, out = null;

        try {
            fis = new FileInputStream(srcFile);
            fos = new FileOutputStream(destFile);

            in = fis.getChannel();
            out = fos.getChannel();

            in.transferTo(0, in.size(), out);
        } catch (FileNotFoundException fnfe) {
            System.out.println("파일을 찾을수 없습니다.");
        } catch (IOException ie) {
            System.out.println("복사할 위치에 파일을 복사할 수 없습니다.");
        } finally {
            try {
                if (fis != null) {
                    fis.close();
                }

                if (fos != null) {
                    fos.close();
                }

                if (in != null) {
                    in.close();
                }

                if (out != null) {
                    out.close();
                }
            } catch (IOException e) {
                e.printStackTrace();
            }
        }
    }

    /**
     * 파일, 디렉토리 삭제 , (하위까지)
     */
    public static void deleteDirsAndFiles(File file) {
        if (file.isDirectory()) {
            if (file.listFiles().length != 0) {
                File[] fileList = file.listFiles();
                for (int i = 0; i < fileList.length; i++) {
                    deleteDirsAndFiles(fileList[i]);
                    file.delete();
                }
            } else {
                file.delete();
            }
        } else {
            file.delete();
        }
    }

    public static void deleteDirsAndFilesExcptJSON(File file) {
        if (file.isDirectory()) {
            if (file.listFiles().length != 0) {
                File[] fileList = file.listFiles();
                for (int i = 0; i < fileList.length; i++) {
                    deleteDirsAndFilesExcptJSON(fileList[i]);
                    file.delete();
                }
            } else {
                file.delete();
            }
        } else {
            String filename = file.getName();
            if (!filename.endsWith(".json")) {
                file.delete();
            }
        }
    }

    public static void deleteDirsAndFilesOnlyWav(File file) {
        if (file.isDirectory()) {
            File[] fileList = file.listFiles();
            if (fileList != null && fileList.length > 0) {
                for (File f : fileList) {
                    deleteDirsAndFilesOnlyWav(f);
                }
            }
        } else {
            String filename = file.getName();
            if (filename.toLowerCase().endsWith(".wav")) {
                file.delete();
            }
        }
    }

    /**
     * 절대경로로 입력된 path 의 파일 및 디렉토리를 삭제한다. 디렉토리인 경우, 재귀호출하여 자식들도 삭제한다.
     */
    public static boolean deleteDir(String absPath) {
        File dir = new File(absPath);
        boolean isDelete = false;
        if (dir.exists()) {
            if (dir.isDirectory()) {
                File[] children = dir.listFiles();
                if (children != null && children.length > 0) {
                    for (int i = 0; i < children.length; i++) {
                        File f = children[i];
                        deleteDir(f.getAbsolutePath());
                    }
                }
            }

            isDelete = dir.delete();
        }

        return isDelete;
    }

    /**
     * 입력된 파일 및 디렉토리를 삭제한다. 디렉토리인 경우, 재귀호출하여 자식들도 삭제한다.
     */
    public static boolean deleteDir(File file) {
        boolean isDelete = false;
        if (file.exists()) {
            if (file.isDirectory()) {
                File[] children = file.listFiles();
                if (children != null && children.length > 0) {
                    for (int i = 0; i < children.length; i++) {
                        File f = children[i];
                        deleteDir(f);
                    }
                }
            }

            isDelete = file.delete();
        }

        return isDelete;
    }

    /**
     * 파일의 파일명을 돌려준다.
     */
    public static String getFilename(String name) {
        String filename = "";

        if (name.indexOf('.') == -1) {
            filename = name;
        } else {
            filename = name.substring(0, name.lastIndexOf('.'));
        }

        return filename;
    }

    public static String getReplaceFilename(String name, String replaceChar) {
        String filename = "";

        if (name.indexOf('.') == -1) {
            filename = name;
        } else {
            filename = name.substring(0, name.lastIndexOf('.'));
        }

        filename = filename.replace(replaceChar, "");

        return filename;
    }

    public static String getReplaceFilename(String name, String replaceChar, String targetChar) {
        String filename = "";

        if (name.indexOf('.') == -1) {
            filename = name;
        } else {
            filename = name.substring(0, name.lastIndexOf('.'));
        }

        filename = filename.replace(replaceChar, targetChar);

        return filename;
    }

    /**
     * 파일의 확장자를 돌려준다.
     */
    public static String getExtension(String name) {
        String ext = "";

        if (name.indexOf('.') == -1) {
            ext = "";
        } else {
            ext = name.substring(name.lastIndexOf('.') + 1);
        }

        return ext;
    }

}
