package daemon.result.dao;

import java.util.List;

import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.session.SqlSessionFactory;

import daemon.request.domain.AnlsVo;
import daemon.result.domain.CourseConVo;
import daemon.result.domain.CourseTagVo;
import daemon.result.domain.VideoConVo;
import daemon.result.domain.VideoTagVo;
import daemon.result.domain.VideoTimelineImgVo;
import daemon.result.domain.VideoTimelineVo;

public class SaveResultDao {
    
    private SqlSessionFactory sqlSessionFactory = null;

    public SaveResultDao(SqlSessionFactory sqlSessionFactory) {
        this.sqlSessionFactory = sqlSessionFactory;
    }
    
    public List<AnlsVo> findSaveCourseList(int countPerOnce) throws Exception {
        List<AnlsVo> list = null;
        
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            list = session.selectList("SaveResult.findSaveCourseList", countPerOnce);
        } finally {
            session.close();
        }
 
        return list;
    }
    
    public AnlsVo findSaveVideo(AnlsVo anlsVo) throws Exception {
        AnlsVo resultVo = null;
        
        SqlSession session = sqlSessionFactory.openSession(true);
        
        try {
            resultVo = session.selectOne("SaveResult.findSaveVideo", anlsVo);
        } finally {
            session.close();
        }
        
        return resultVo;
    }
    
    public List<AnlsVo> findSaveVideoList(AnlsVo anlsVo) throws Exception {
        List<AnlsVo> list = null;
        
        SqlSession session = sqlSessionFactory.openSession(true);
        
        try {
            list = session.selectList("SaveResult.findSaveVideoList", anlsVo);
        } finally {
            session.close();
        }
        
        return list;
    }
    
    public void deleteCourseContent(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteCourseContent", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void deleteCourseHashTag(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteCourseHashTag", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void deleteVideoContent(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteVideoContent", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void deleteVideoHashTag(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteVideoHashTag", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void deleteVideoTmln(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteVideoTmln", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void deleteVideoTmlnImg(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.delete("SaveResult.deleteVideoTmlnImg", anlsVo);
        } finally {
            session.close();
        }
    }
    
    public void insertCourseContent(CourseConVo courseConVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertCourseContent", courseConVo);
        } finally {
            session.close();
        }
    }
    
    public int countCourseTag(CourseTagVo courseTagVo) throws Exception {
        int count = 0;
        
        SqlSession session = sqlSessionFactory.openSession(true);
        
        try {
            count = session.selectOne("SaveResult.countCourseTag", courseTagVo);
        } finally {
            session.close();
        }
        
        return count;
    }
    
    public void insertCourseTag(CourseTagVo courseTagVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertCourseTag", courseTagVo);
        } finally {
            session.close();
        }
    }
    
    public void insertVideoContent(VideoConVo videoConVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertVideoContent", videoConVo);
        } finally {
            session.close();
        }
    }
    
    public void updateVideoPreview(VideoConVo videoConVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.updateVideoPreview", videoConVo);
        } finally {
            session.close();
        }
    }
    
    public int countVideoTag(VideoTagVo videoTagVo) throws Exception {
        int count = 0;
        
        SqlSession session = sqlSessionFactory.openSession(true);
        
        try {
            count = session.selectOne("SaveResult.countVideoTag", videoTagVo);
        } finally {
            session.close();
        }
        
        return count;
    }
    
    public void insertVideoTag(VideoTagVo videoTagVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertVideoTag", videoTagVo);
        } finally {
            session.close();
        }
    }
    
    public List<VideoTimelineVo> findSaveTimelineList(AnlsVo anlsVo) throws Exception {
        List<VideoTimelineVo> list = null;
        
        SqlSession session = sqlSessionFactory.openSession(true);
        
        try {
            list = session.selectList("SaveResult.findSaveTimelineList", anlsVo);
        } finally {
            session.close();
        }
        
        return list;
    }
    
    public void insertVideoTimeline(VideoTimelineVo videoTimelineVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertVideoTimeline", videoTimelineVo);
        } finally {
            session.close();
        }
    }
    
    public void insertVideoTimelineImg(VideoTimelineImgVo videoTimelineImgVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);
         
        try {
            session.insert("SaveResult.insertVideoTimelineImg", videoTimelineImgVo);
        } finally {
            session.close();
        }
    }

}