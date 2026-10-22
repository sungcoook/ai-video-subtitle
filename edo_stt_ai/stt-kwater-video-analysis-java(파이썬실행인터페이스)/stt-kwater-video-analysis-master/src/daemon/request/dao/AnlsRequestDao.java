package daemon.request.dao;

import java.util.List;

import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.session.SqlSessionFactory;

import daemon.request.domain.AnlsLogVo;
import daemon.request.domain.AnlsVo;

public class AnlsRequestDao {

    private SqlSessionFactory sqlSessionFactory = null;

    public AnlsRequestDao(SqlSessionFactory sqlSessionFactory) {
        this.sqlSessionFactory = sqlSessionFactory;
    }

    public List<AnlsVo> findAnlsCourseList(int countPerOnce) throws Exception {
        List<AnlsVo> list = null;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            list = session.selectList("AnlsRequest.findAnlsCourseList", countPerOnce);
        } finally {
            session.close();
        }

        return list;
    }

    public int findCourseRuntime(AnlsVo anlsVo) throws Exception {
        int runtime = 0;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            runtime = session.selectOne("AnlsRequest.findCourseRuntime", anlsVo);
        } finally {
            session.close();
        }

        return runtime;
    }

    public int findCourseNmtm(AnlsVo anlsVo) throws Exception {
        int count = 0;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            count = session.selectOne("AnlsRequest.findCourseNmtm", anlsVo);
        } finally {
            session.close();
        }

        return count;
    }

    public List<AnlsVo> findAnlsVideoList(AnlsVo anlsVo) throws Exception {
        List<AnlsVo> list = null;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            list = session.selectList("AnlsRequest.findAnlsVideoList", anlsVo);
        } finally {
            session.close();
        }

        return list;
    }

    public void updateCourseAnlsStts(AnlsVo anlsVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            session.update("AnlsRequest.updateCourseAnlsStts", anlsVo);
        } finally {
            session.close();
        }
    }

    public void insertVideoAnlsLog(AnlsLogVo anlsLogVo) throws Exception {
        SqlSession session = sqlSessionFactory.openSession(true);

        try {
            session.update("AnlsRequest.insertVideoAnlsLog", anlsLogVo);
        } finally {
            session.close();
        }
    }

    public AnlsVo findLastSuccessAnls(AnlsVo anlsVo) throws Exception {
        AnlsVo resultVo = null;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
        	resultVo = session.selectOne("AnlsRequest.findLastSuccessAnls", anlsVo);
        } finally {
            session.close();
        }

        return resultVo;
    }

    public String findVdoAnlsTreeKoSbttl(AnlsVo anlsVo) throws Exception {
        String vdoAnlsTreeKoSbttl = null;

        SqlSession session = sqlSessionFactory.openSession(true);

        try {
        	vdoAnlsTreeKoSbttl = session.selectOne("AnlsRequest.findVdoAnlsTreeKoSbttl", anlsVo);
        } finally {
            session.close();
        }

        return vdoAnlsTreeKoSbttl;
    }
}