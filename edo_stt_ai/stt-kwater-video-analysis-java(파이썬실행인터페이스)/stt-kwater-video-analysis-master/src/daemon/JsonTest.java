package daemon;

import java.io.File;

import com.fasterxml.jackson.core.json.JsonReadFeature;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;

import daemon.result.domain.CourseDto;

public class JsonTest {

    public static void main(String[] args) {
        try {
            File file = new File("D:/2472.json");
            if (file.exists()) {
                ObjectMapper objectMapper = new ObjectMapper();
                objectMapper.configure(JsonReadFeature.ALLOW_UNESCAPED_CONTROL_CHARS.mappedFeature(), true);
                CourseDto courseDto = objectMapper.readValue(file, new TypeReference<CourseDto>() {
                });
                
                System.out.println(courseDto);
            } else {
                System.out.println("File not found.");
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

}
